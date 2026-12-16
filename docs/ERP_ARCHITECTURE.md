# Wellserve ERP – Complete Architecture (Rental + Machine Shop)

Draft v1 · Roman Urdu + English technical terms · Prepared with Claude

Last updated: 2026-11-16 11:40

> Yeh document aap ki requirements (40+ concurrent users, internal + vendors, alag alag databases, internet outage mein kaam, AI agents) ko saamne rakh kar likha gaya hai. Jahan mujhe andaza lagana pada wahan **[ASSUMPTION]** likha hai, aur aakhir mein "Open questions" ki list hai.

---

## 1. Requirements jo maine samjhi

| Operation | Department | Logins | Databases |
|---|---|---|---|
| Rental | **TRS** | Admin, Supervisor, Crew Supervisor, Vendor | 3 **[ASSUMPTION: 3 alag kism ka data, confirm karna hai]** |
| Rental | **BHA** | Admin, Supervisor, Vendor | 1 |
| Rental | **Fishing** | Admin, Supervisor, Vendor | 1 |
| Machine Shop | **External Repair** | Admin, Supervisor, Vendor | 2 |
| Machine Shop | **Manufacturing External** | Admin, Supervisor, Vendor | 2 |
| Machine Shop | **QC** (machine shop se linked) | Admin, Supervisor | 1 |

Total: **10 databases**, **4 login types**, har department ke apne QA-controlled formats (documents development ke waqt discuss honge).

Baqi requirements:
- Aik waqt mein **40+ logins**, kuch company ke andar ke, kuch vendors (external).
- Sab forms aapas mein linked, aur internal + external communication aik hi system mein.
- Ek click par deploy, traffic khud sambhale, tez aur smooth chale.
- **Internet band ho to kaam rukna nahi chahiye.**
- Jahan zaroorat ho wahan **AI agents** lag saken.
- Formats QA-controlled hain, print bilkul original jaisa.

---

## 2. Pehle chaar sachchaiyan (reality check)

1. **40+ concurrent users chhota load hai.** Aik theek server (2–4 CPU) yeh sambhal leta hai. Asal mushkilat load ki nahi, in ki hain: vendors ka data alag rakhna (security), offline kaam, QA documents ka exact print, aur AI agents ki hifazat. Isliye architecture "bohot bara" nahi, **"mazboot aur saaf"** hona chahiye.
2. **"Kabhi band na ho" 100% mumkin nahi.** Practical target **99.9%** (saal mein lagbhag 8–9 ghante) ya **99.95%** rakhein, aur batayein kitna data zaya ho sakta hai (RPO) aur wapas chalne mein kitna waqt (RTO).
3. **"Alag database" aur "forms aapas mein linked" aik doosre se takrate hain.** PostgreSQL mein aik database se doosre database ki table ke saath seedha foreign key ya join nahi hota. Hal section 5 mein hai.
4. **Rig sites par internet kamzor hota hai.** Is liye offline-first design sirf office ke liye nahi, field crews ke liye bhi zaroori hai.

---

## 3. Mashwara diya gaya architecture (ek nazar mein)

```
   Vendors / Engineers / Admin  (browser, tablet, phone)
                  │  HTTPS
        ┌─────────▼──────────┐
        │ Cloudflare / WAF    │  DDoS, rate limit, TLS, caching
        └─────────┬──────────┘
        ┌─────────▼──────────┐
        │ Load Balancer       │  2+ app instances, health checks
        └───┬────────────┬───┘
   ┌────────▼───┐   ┌────▼───────┐
   │ App node 1 │   │ App node 2 │   Web UI + API (modular monolith)
   └────┬───────┘   └────┬───────┘   modules: TRS | BHA | Fishing | ExtRepair | MfgExternal | QC | Admin
        │   Auth (Keycloak)  │  Redis (cache/queue)
   ┌────▼─────────────────────▼────┐
   │ PostgreSQL (HA, auto-failover) │  10 schemas/databases, per-department roles
   └────┬──────────────────────────┘
        │
   ┌────▼────────┐  ┌───────────────┐  ┌──────────────────┐
   │ Object store │  │ Document      │  │ Agent runtime     │
   │ (PDFs, files)│  │ worker (QA    │  │ (AI agents, queue,│
   └─────────────┘  │ templates→PDF)│  │ approvals, audit) │
                    └───────────────┘  └──────────────────┘
   Offline layer: PWA on every device (local queue → sync when online)
```

**Modular monolith, microservices nahi.** Aik hi code-base, lekin har department ka apna module (apna folder, apni tables, apne rules). Is se development tez, debug aasan, aur kharcha kam. Jab koi module bohot bara ho jaye to usay baad mein alag service bana sakte hain, kyunke boundaries pehle se saaf hongi.

---

## 4. Technology stack

| Hissa | Mashwara | Wajah |
|---|---|---|
| Frontend | **Next.js (React) + TypeScript** | Forms ke liye mazboot, PWA/offline support, aik language |
| Backend API | **NestJS (TypeScript)** ya Next.js API | Modules, validation, permissions saaf tareeqe se |
| Database | **PostgreSQL 16** | Row Level Security, JSON, transactions, mature HA |
| Cache / Queue | **Redis** (ya PostgreSQL queue jaise pg-boss) | Sessions, background jobs |
| Login | **Keycloak** (self-host) ya managed (Entra External ID, Auth0) | Roles, MFA, vendor onboarding, SSO baad mein |
| File storage | **S3-compatible** (cloud S3 / MinIO) | PDFs, attachments, versioning |
| Document engine | **Python service** (jo aap ke paas ban chuki hai: template fill + LibreOffice PDF) | QA templates ka exact print |
| Agents | Alag **agent runtime** + MCP/API tools | Section 11 |
| Deploy | **Docker containers + CI/CD** | Section 8 |
| Monitoring | Grafana/Prometheus ya managed APM + Sentry | Section 8 |

---

## 5. Database design

### 5.1 Alag database kaise, aur links kaise
**Hurdle:** PostgreSQL mein database A ki table ko database B se foreign key nahi mil sakti. Lekin aap ke formats aapas mein linked hain (jaise Job → DN → TPT, Machine Shop → QC).

**Mashwara:** aik hi PostgreSQL cluster/database mein **har department ka apna schema**, aur har schema ka apna database role (user):

```
erp_db
├── schema trs_*      (3 data groups: trs_ops, trs_vendor, trs_crew  [ASSUMPTION])
├── schema bha
├── schema fishing
├── schema ext_repair
├── schema mfg_external
├── schema qc
└── schema core        (users, roles, vendors, audit log, document templates, agent tasks)
```
- Har department ka data **alag** hai (alag permissions, alag backup/restore ho sakta hai), lekin **asli foreign keys aur transactions** bhi chalte hain.
- Jo cheez bilkul alag chahiye (kisi client ke contract ki wajah se, ya security audit mein), usay baad mein **alag database** mein nikaal sakte hain (logical replication / API link). Pehle se module boundaries saaf rakhne se yeh asaan hota hai.
- Agar abhi se 10 bilkul alag databases chahiye, to cross-department links **API ya event** ke zariye honge, foreign key ke zariye nahi. Is se kaam sust aur mushkil hota hai. Meri raye: schemas.

### 5.2 Vendor ka data alag rakhna (sab se zaroori)
- Har vendor aik **organization** hai. Har record par `vendor_id` hota hai.
- **Row Level Security (RLS)** database ke andar lagayein: vendor ka login sirf apni rows dekh sake, chahe application mein bug ho.
- Vendor ko sirf wahi forms/fields dikhein jo uske hissay ke hain (field-level permissions).

### 5.3 Har tabdeeli ka record (audit)
- `created_by`, `updated_by`, timestamps, aur **append-only audit log** (kisne, kab, kya badla, purani/nayi value).
- Issued QA documents **immutable** hon. Tabdeeli = naya revision, purana mehfooz.

### 5.4 Numbering (Del No, Job No)
- Del No abhi aap khud type karte hain (department code ke saath). Server unique rakhega.
- **Offline hurdle:** do log offline aik hi number likh sakte hain. Hal: sync par conflict check, ya har device/user ko number ka block (range) pehle se dena, ya offline par "provisional" number jo online hone par official ban jaye.

---

## 6. Login aur permissions

### 6.1 Roles
| Role | TRS | BHA | Fishing | Ext Repair | Mfg External | QC |
|---|---|---|---|---|---|---|
| Admin | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Supervisor | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Crew Supervisor | ✔ (sirf TRS) | – | – | – | – | – |
| Vendor | ✔ (apna) | ✔ (apna) | ✔ (apna) | ✔ (apna) | ✔ (apna) | ✘ |

Is ke ilawa **agent users** (section 11), jin ke apne limited rights hon.

### 6.2 Design
- **RBAC** (role + department + vendor scope). Misal: "Supervisor, TRS" ya "Vendor, Khan Transport, TRS".
- **MFA** Admin aur Supervisor ke liye lazmi, vendors ke liye bhi (kam az kam authenticator ya email OTP).
- Vendor onboarding: Admin invite bheje → vendor khud password set kare → Admin manzoor kare.
- Session timeout, login attempt limit, aur "kaun kab login hua" ka record.
- Internal users ke liye baad mein **SSO** (company email) lagaya ja sakta hai.

---

## 7. QA-controlled documents (Document engine)

Jo aap ke saath ab tak ban chuka hai (DN QAF-002, TPT QAF-034) wohi pattern poore ERP ke liye:

1. **Template library:** har format ki original Excel/Word file version ke saath mehfooz (QAF-002 Issue 0.7 wagera). QA naya issue de to nayi version upload, purane documents purane format par hi print hon.
2. **Web form** usi measurements ka, data database mein.
3. **Official PDF:** server original template mein sirf data bhar kar PDF banata hai (layout, header, footer, borders unchanged).
4. **Issue / lock:** issue hone ke baad document lock; PDF object storage mein checksum ke saath.

**Hurdles:**
- **LibreOffice** aik waqt mein aik hi process ke liye theek hai; ziada users ke liye **queue + worker pool** (har worker ka alag profile folder) chahiye.
- Fonts: Calibri Linux server par nahi hota; **Carlito** (metric-compatible) ya asli fonts install karne honge, warna line/page breaks badal sakte hain.
- Word/Excel ke asli rendering se LibreOffice mein chhoti farq aa sakti hain. Har template ke liye **visual regression test** (original aur naye PDF ka muqabla) lazmi.
- Zyada rows wale forms (jaise TPT ke 10+ trips) mein page break qaidon ki zaroorat; hum yeh pehle hi hal kar chuke hain.
- QA jab template badle to code tootna nahi chahiye: cells ka mapping **config file** mein ho.

---

## 8. Deployment aur High Availability

### 8.1 Kahan deploy karein
| Option | Faida | Nuqsan |
|---|---|---|
| **A. Cloud (mashwara)** | HA, backup, scaling aasan, vendors ke liye internet-facing | Mahana kharcha; internet ke bina office se access nahi |
| B. Office mein server (on-prem) | LAN par tez, internet band par bhi chalta | Bijli/hardware/security aap ka zimma, vendors ke liye inbound access mushkil |
| C. Hybrid (cloud + office local node) | Dono ke faide | Sab se complex (data sync conflicts) |

**Mashwara:** shuru mein **A (Cloud)** + office mein dual internet + offline-first apps (section 9). Hybrid tabhi jab outages bohot lambe aur aam hon.

Region: Pakistan ke qareeb ke cloud regions (jaise Mumbai ya UAE) ya Pakistan ke local data centers dono dekhne chahiye. Latency, data-residency aur client contracts **development se pehle verify** karein. Mere paas abhi in ke exact rates/regions ki tasdeeq nahi, isliye woh aap develop ke waqt check karenge.

### 8.2 "Ek click" deployment
- Code **GitHub** mein, **CI/CD (GitHub Actions)**: push → test → build container → deploy.
- **Rolling / blue-green deploy:** nayi version chalti hai, theek ho to traffic is par, warna **ek click rollback**. Users ko interruption nahi.
- Database migrations **backward-compatible** (pehle naya column jorna, phir code, phir purana hatana), taake deploy ke dauran system na ruke.
- Environments: **dev → staging → production**. Production mein direct tabdeeli nahi.

### 8.3 Traffic sambhalna
- **Load balancer** ke peechay kam az kam 2 app instances; health check fail ho to instance khud hat jaye.
- **Autoscaling** (CPU par) on rakhein, lekin 40–100 users ke liye 2 instances kaafi hain.
- Managed **PostgreSQL HA** (primary + standby, auto-failover) aur **PgBouncer** (connection pooling).
- Heavy kaam (PDF banana, AI) **background queue** mein, taake screen sust na ho.
- Cloudflare: caching, DDoS, bot rokna.

### 8.4 Backup aur disaster recovery
- Database: **point-in-time recovery**, roz ka full backup, **doosre region mein copy**.
- Files: object storage versioning + cross-region copy.
- **Restore test** har 3 mahine (backup tab hi theek hai jab restore hota hai).
- Target numbers (tajwez): **RPO ≤ 5 min, RTO ≤ 1 ghanta** [ASSUMPTION, aap tasdeeq karein].

---

## 9. Internet band ho to kaam kaise chale

Teen layers, sasti se mehngi tak:

**Layer 1 – Office ka internet (sab se pehle karein)**
- **Do alag ISP** (ek fibre + doosri alag company ya 4G/5G) aur **dual-WAN failover router**. Aik band, doosri khud chal jati hai (kuch second).
- UPS/generator network equipment ke liye.

**Layer 2 – Offline-first apps (PWA)** – **asli hal**
- Har form browser mein **PWA** ki tarah chale: data pehle device par (IndexedDB) save, phir server par sync.
- Internet na ho to user form bhar sakta hai, "Pending sync" nishan dikhe, aur online hote hi data khud chala jaye.
- **Provisional PDF** offline browser se, **Official PDF** sync ke baad server se.
- Conflict rule: har record ka aik "owner" jo edit kare; sync par version check; issued documents kabhi overwrite nahi hote; conflict aaye to Supervisor ko review ke liye dikhe.
- **Hurdles:** iPhone/Safari mein background sync kamzor hai (app khulne par sync); local data ki **encryption** aur lost device par remote wipe; bohot bari files offline mushkil; naye login ke liye internet lazmi (pehle se login hona chahiye).

**Layer 3 – Office local node (sirf agar zaroori)**
- Office mein chhota server jo LAN par internal users ko service deta hai aur internet aate hi cloud se sync karta hai. Jawab sirf tab jab outages lambe aur aam hon, kyunke sync ke conflicts mushkil hote hain.

**Vendors:** vendor ka internet band ho to woh us ka masla hai, lekin PWA unhein bhi form offline bharne dega.

---

## 10. Performance (40+ concurrent users)

- Indexes har search column par (job no, DN no, vendor, date), pagination har list mein.
- Cache: dropdowns, master data (clients, rigs, wells) Redis mein.
- Files DB mein nahi, object storage mein.
- Load test (k6 ya Locust) development ke aakhir mein: **100–150 concurrent** par test karein, tabke 40 ke liye kaafi margin ho.
- Monitoring: response time, errors, slow queries, queue length, disk, aur alert (SMS/WhatsApp/email).
- Frontend: code splitting, bari tables par virtual scrolling, images compress.

---

## 11. AI agents ki jagah

**Agents ko jagah dene ke liye in cheezon ki bunyaad shuru se rakhni hai:**

1. **API-first:** har cheez (job, DN, TPT, repair job) API se bhi chale. Har module OpenAPI spec aur **MCP server** deta hai, taake agents "tools" ki tarah use karein.
2. **Event log / outbox:** har tabdeeli par event ("DN issued", "TPT submitted") queue mein jaye. Agents in events par chalti hain (misal: "TPT submit hua → checker agent chalao").
3. **Agent users:** har agent ka apna login (service account), apne limited rights (read-only ya sirf kuch fields likhna), apni rate limit aur kharcha limit.
4. **Task queue:** "yeh TPT check karo", "is vendor ka invoice milao" jaise kaam queue mein, agents utha kar karein, retry/timeout ke saath.
5. **Human approval gate:** QA documents ya paise se jure kaam par agent **draft** banaye, insaan **manzoor** kare. Agent par bharosa barhne par kuch approvals hata sakte hain.
6. **Audit:** har agent action ka record (kya dekha, kya kiya, kyun). Agent ka kaam **rollback** ho sake.
7. **Knowledge:** documents/SOPs par search ke liye **pgvector** (RAG), taake agent jawab ke saath sabut dikhaye.

**Misalein jahan agents lagengi:** TPT/DN auto-fill aur ghaltiyan pakadna, vendor ke documents ki verification, invoice aur job matching, expiring certificates ki yaad dihani, scanned documents se data nikalna (OCR), reports ka draft, supervisor ko summary.

**Hurdles:**
- **Prompt injection:** vendors jo text/files upload karte hain agent unhein parh kar galat hukam maan sakti hai. Isliye vendor ka data "ghair-mutabar" mana jaye, agent ke rights kam rakhe jayein, aur kisi bhi likhe hue hukam par unchi action (paise, issue, delete) na ho.
- **Hallucination:** agent ka output **schema se validate** ho, kabhi seedha database mein na likhe.
- **Kharcha:** har agent ka budget aur monitoring.
- **Data privacy:** kaun sa data bahar model ko ja raha hai, iski policy; hassas data ki masking.
- **Testing:** agents ke liye alag evaluation set; nayi version se pehle test.

---

## 12. Technical hurdles register

| # | Hurdle | Khatra | Hal |
|---|---|---|---|
| 1 | Cross-database links | Foreign key/join nahi | Schemas aik cluster mein, ya API/event links |
| 2 | Vendor data leak | Bohot bara | RLS + field permissions + audit + pen test |
| 3 | LibreOffice concurrency | PDF fail/sust | Queue + worker pool + alag profiles |
| 4 | Fonts / pagination farq | Print original se alag | Fonts install + visual regression tests |
| 5 | QA template change | Mapping toot jaye | Mapping config file, template versioning |
| 6 | Offline sync conflicts | Data ghalat/duplicate | Owner rule, versions, review queue |
| 7 | Duplicate Del No (offline) | Numbering toot jaye | Number blocks / provisional numbers |
| 8 | Weak rig internet | Kaam ruk jaye | PWA offline-first, chhoti payloads |
| 9 | iOS offline limits | Sync late | App khulne par sync, Android tablets tarjeeh |
| 10 | Stolen/lost device | Offline data leak | Local encryption, remote wipe, short sessions |
| 11 | Deploy ke dauran downtime | Users nikal jayen | Rolling/blue-green, backward-compatible migrations |
| 12 | Backup ka bharosa | Restore fail | Quarterly restore test, cross-region copy |
| 13 | Agent prompt injection | Ghalat action | Least privilege, approval gate, untrusted-input handling |
| 14 | Agent ki ghaltiyan | Ghalat data | Schema validation, draft-then-approve |
| 15 | Ek bara software, kai team members | Code ulajh jaye | Modular monolith, coding rules, tests, code review |
| 16 | Data residency / contracts | Legal masla | Hosting region development se pehle tay karein |
| 17 | Vendors ki IT ki kamzori | Weak passwords | MFA, rate limit, onboarding ke qawaid |
| 18 | Purana data (Excel) | Import ki ghaltiyan | Import tool + validation report, staging mein test |

---

## 13. Security (khulasa)

- HTTPS har jagah; Cloudflare WAF; rate limit; IP allowlist optional Admin ke liye.
- Passwords hash, MFA, session expiry; secrets **secret manager** mein.
- RLS, least privilege database roles, har department ka alag DB user.
- Backups encrypted; production access sirf chand logon ko, log ke saath.
- Pehle go-live se **security review / penetration test**.
- Logs mein personal ya hassas data na aaye.

---

## 14. Roadmap (tarteeb)

| Phase | Kaam |
|---|---|
| **0 – Foundation** | Repo, CI/CD, environments, login + roles + vendor orgs, audit log, document engine, base UI, PWA offline skeleton |
| **1 – TRS** | Job, DN (QAF-002), TPT (QAF-034), baaqi TRS formats, vendor portal, Crew Supervisor screens |
| **2 – BHA, Fishing** | Formats discuss karke bana'na, vendor logins |
| **3 – Machine Shop** | External Repair, Manufacturing External, phir **QC** (link ke saath) |
| **4 – AI agents** | Event bus, agent users, approvals, pehle 2–3 agents (checker, auto-fill, reminder) |
| **5 – Hardening** | Load test, pen test, DR drill, training, go-live |

Phase 0 sab ka bunyad hai. Isay jaldi na kiya to baad mein har module mein dobara kaam karna parega.

---

## 15. Open questions (jo mujhe aap se chahiye)

1. **TRS ke "3 databases"** se kya muraad hai (vendor data, engineer data, aur teesra?)
2. Kitne **vendors** hain, aur kya ek vendor kai departments mein hoga?
3. **Crew Supervisors** rigs par kaise kaam karte hain: phone, tablet, laptop? Internet kitna kamzor?
4. Internet outage **kitni baar aur kitni der** ke liye hota hai? (is se Layer 3 ka faisla hoga)
5. **Hosting:** cloud theek hai ya data Pakistan ke andar hona zaroori hai (client ya contract ki shart)?
6. Kya **purane Excel data** ko ERP mein import karna hai? Kitna?
7. Kya ERP ko Finance/Accounts software ya email/WhatsApp se jorna hai?
8. Hamari team mein kitne developers hain, aur budget/mahana hosting ki hudood?
9. QA ke formats mein **zubaan** sirf English hai ya Urdu bhi?

---

## 16. Project status (live)

| Cheez | Haalat |
|---|---|
| Delivery Ticket QAF-002 (xlsx): web form + official PDF (template XML fill) | Mukammal |
| TRS database: table `jobs` (49 columns) + API (`/api/jobs`) | Mukammal, kisi se linked nahi |
| TPT QAF-034 (docx): web form (10 rows, max 29) + official PDF (trips 6+ extra pages) | Mukammal |
| Architecture document (yeh file) | v1 |
| DN -> TPT auto-fill, Transporter login portal, Job screen, Excel import | Baqi (user step by step batayega) |
| Dev environment (Node, Git, PostgreSQL) + repo skeleton | Mukammal (Phase 0 Step 1) |
| DN <- inventory (`trs_mpi`): Serial No likhne par Description auto (sirf parhna) | Mukammal, user ne test kiya: API link ho gaya |
| DN: auto Job No / Del No, Excel jaisi keys, Description edit (✎) | Mukammal (user ne test kiya) |
| DN: Save (inventory `stock_movements`) + Download PDF/Excel + Saved DNs / TRS Jobs viewer pages | Mukammal (user ne test kiya) |
| DN -> TRS `jobs` (database `trs`): job_no, customer, rig, well, power unit/tong/fms/spider/jam, date of delivery | Mukammal (user ne test kiya) |

### Jo rules hamesha follow karne hain (naya Claude pehle yeh parhe)
1. User **Roman Urdu** mein likhta hai. Jawab Roman Urdu mein, chhote, **step by step**, exact commands ke saath (Windows PowerShell, VS Code).
2. Saare formats **QA-controlled** hain: web form original ke measurements par, **official print = original template mein sirf data bhar kar PDF**. Browser print sirf andaza.
3. **Kuch bhi link na karein** jab tak user khud step by step na bataye. Ab tak sirf yeh linked hai (user ke kehne par): **(a) DN -> `trs_mpi` inventory: serial se Description (parhna), aur Save par `stock_movements` mein 'issue' lines (sirf wohi tools jo inventory se chune gaye); `equipment.status` nahi badalta. (b) DN -> `trs.jobs`: Save par job row banti/update hoti hai, sirf in fields ke liye: job_no, customer, rig_name, well_no, power_unit_no, tong_no, fms_no, spider_no, jam_no, date_of_delivery.** Baqi kuch linked nahi (ERAT DN #, return date, wagaira).
4. DN: **Job No aur Del No ab auto** (Job `11-26/0001` = 11 TRS code, 26 saal, 0001 running; Del No `11-26/0001-1`, usi job ke agle DN par `-2`, `-3`; dono editable rahte hain); Date, Contact editable; **Protectors khula (formula nahi)**; **Time khula (handwritten)**; neeche DATE = upar wali Date (auto); purane sample naam (Bilal, Adeel, NGR-422) pehle se bhare na hon.
5. Form ke upar bar mein QAF code na dikhe; "QAF-xxx Issue" sirf **print footer** mein.
6. TPT mein **kam az kam 10 trip rows** (max 29).
7. Kisi cheez ka **andaza lagana pade to [ASSUMPTION] likhein** aur puchein; jo cheez verify nahi ki (rates, regions) usay verify-nahi-kiya batayein.
8. **GLOBAL RULE:** conversation limit ~85% ho to Claude **khud** updated `.md` bana kar de (aur har bare milestone par). Exact % nazar nahi aata, isliye andaza lagayein.
9. Har step ke baad is file ke **RESUME POINT** aur **Development log** update hon (section 17 dekhein).

---

## 17. Continuation protocol - kisi bhi Claude login se wahin se shuru

**Sach (limit):** Claude ke alag logins/chats aapas mein yaad share nahi karte, aur Claude aap ke computer ki file khud update nahi kar sakta. Isliye **yeh md file + project ka zip = poori yaaddasht**. Dono naye chat mein den to koi bhi Claude wahin se shuru karega.

### A. Jab kaam rokein (2 minute)
1. Step khatam hone par is file ko update karein (ya Claude se updated md maangein):
   ```
   python docs\erp_doc.py all "Step 1 done: Node, Git, PostgreSQL installed"
   python docs\erp_doc.py resume "Agla kaam: ... (jahan rukay wahan se, exact command ya file ka naam)"
   ```
   `all` = log + file manifest (sab files ki list, size, hash) khud likh deta hai. `resume` = "ab kya karna hai" likhta hai.
2. Project ka **snapshot zip** banayein (databases/node_modules/.git chhor kar):
   ```
   tar -a -c -f "$env:USERPROFILE\Desktop\erp-snapshot.zip" --exclude "*.db" --exclude node_modules --exclude .git -C C:\ERP wellserve-erp
   ```
   Agar `tar` na chale to `C:\ERP\wellserve-erp` ko right-click -> Send to -> Compressed folder.

### B. Naye Claude login/chat mein pehla message
Dono files upload karein (**ERP_ARCHITECTURE.md** aur **erp-snapshot.zip**) aur yeh likhein:
```
Yeh Wellserve Oilfield ERP ka project hai. Upload ki hui ERP_ARCHITECTURE.md poori parho,
khaas kar section 16 (rules), 17, 18 (RESUME POINT) aur 19 (log). erp-snapshot.zip mein ab tak ka code hai.
Rules follow karo (Roman Urdu, step by step, kuch link nahi jab tak main na kahun, QA formats 100% same).
Pehle batao tum ne kya samjha aur RESUME POINT se kaun sa agla step karoge, phir mere "haan" par shuru karo.
```

### C. Agar purana Claude hi chal raha ho
Har bare step par Claude updated md deta hai: usay download karke `docs\` mein purani ki jagah rakhein, phir `erp_doc.py` commands chalayein.

### D. Behtar tareeqa (mashwara): Git
`git` mein har step ek "commit" hota hai (poori history, wapas jane ka option). Step 1 mein hum Git lagayenge, phir snapshot ke saath `git log` bhi kaafi hoga.

---

## 18. RESUME POINT (yahan se shuru karein)

<!-- RESUME:START -->
**Updated 2026-11-04 11:35**

DN (port 8000, `start_dn.ps1` se chalayen) ab do databases se juda hai aur user ne test kar ke OK kiya:
- `trs_mpi` inventory: serial se Description (`keyword`), Save par `stock_movements` mein tools.
- `trs.jobs`: Save par job row (job_no, customer, rig_name, well_no, power_unit_no, tong_no, fms_no, spider_no, jam_no, date_of_delivery).
Auto Job No / Del No (`dn_numbers.json`), Excel jaisi keys, Description edit (✎), Download PDF/Excel, `/saved` aur `/jobs` viewer pages.

**Baqi / agla kaam (user se puchna):**
1. Equipment pehchan (Tong/Spider/Power Unit/FMS/Jam) sirf Description ke naam se hoti hai; test mein kuch ghalat nikle to `classify` theek karna.
2. Duplicate serials (`HT 50` ek hi category mein 7 baar, `88208` D.P.A.O dono tabs mein): sawal baqi, user ne 'abhi chor do' kaha tha.
3. `dn_numbers.json` ka start number: agar `trs.jobs` mein 2026 ke job pehle se hain to `last_job` set karna; file ka backup rakhna. DN ke job numbers `jobs` table se check nahi hote.
4. `start_all.bat` DN server ko `PGPASSWORD` ke baghair chalata hai: `start_dn.ps1` se jorna.
5. Save abhi `equipment.status` nahi badalta (available/issued): user chahe to batayega.
6. Jobs table ke baqi columns (ERAT DN #, return date, etc.) abhi DN se linked nahi.
Uske baad user batayega: inspection vendor portal, ya agla link.
<!-- RESUME:END -->

---

## 19. Development log

<!-- LOG:START -->
- 2026-10-30 · Delivery Ticket QAF-002: web form + official PDF (original xlsx template, XML fill) bana, server port 8000.
- 2026-10-30 · Folder structure `wellserve-erp\modules\operations\trs\...` set kiya.
- 2026-10-31 · TRS database (SQLite): table `jobs` (49 headings), API port 8001. DN tables hata diye (user: kuch link nahi).
- 2026-10-31 · TPT QAF-034 (docx): web form + official PDF, port 8002.
- 2026-11-02 · TPT 10 rows minimum (max 29), extra pages 6+ trips; start_all.bat.
- 2026-11-02 · Complete ERP architecture document (v1) bana; PROJECT_HANDOFF.md is file mein mila di gayi.
- 2026-11-02 · Continuation protocol + erp_doc.py (auto manifest/log) add hua.
- 2026-11-03 16:34 · TRS PostgreSQL database trs bana: table jobs (49 columns), kisi se linked nahi
- 2026-11-03 16:41 · Step 1 mukammal: Node, Git, PostgreSQL ready; project Git mein; pehla commit
- 2026-11-04 09:34 · TRS MPI database trs_mpi bana: 32 categories, 1285 items, 4 calibration registers, inspection+agent hooks, kuch linked nahi
- 2026-11-04 09:37 · Step 1 mukammal: Node, Git, PostgreSQL ready; project Git mein; pehla commit
- 2026-11-04 09:28 · DN <- inventory: server.py mein `/api/serial` (trs_mpi, read-only, psycopg); Serial No se Description auto; ek se zyada match par list; NN/? ignore.
- 2026-11-04 09:28 · DN: Excel jaisi keys, Description edit (✎), auto Job No/Del No (`dn_numbers.json`, `/api/numbers`), New Job No. / Next DN (same job) buttons; `start_dn.ps1` launcher. Browser mein test hua.
- 2026-11-04 11:35 · DN: Description ab `keyword` se; Save (`stock_movements`), Download PDF/Excel, Saved DNs aur TRS Jobs viewer pages. Test hua.
- 2026-11-04 11:35 · DN -> `trs.jobs` link (job_no, customer, rig_name, well_no, power_unit_no, tong_no, fms_no, spider_no, jam_no, date_of_delivery), Save result box. User ne test kar ke OK kiya.
- 2026-11-04 16:48 · DN: keys, description edit, auto job/del number
- 2026-11-10 13:14 · DN: keys, description edit, auto job/del number
- 2026-11-11 17:08 · DN: keys, description edit, auto job/del number
- 2026-11-11 17:09 · DN: keys, description edit, auto job/del number
- 2026-11-12 14:53 · DN: keys, description edit, auto job/del number
- 2026-11-13 10:33 · DN: keys, description edit, auto job/del number
- 2026-11-13 10:56 · DN: keys, description edit, auto job/del number
- 2026-11-16 11:39 · DN: keys, description edit, auto job/del number
- 2026-11-16 11:40 · DN: keys, description edit, auto job/del number
<!-- LOG:END -->

---

## 20. Code map

### Ports aur commands (PowerShell, har server ke liye alag terminal, ya `trs\start_all.bat`)
```
cd C:\ERP\wellserve-erp\modules\operations\trs\delivery-ticket ; python server.py   # DN   http://localhost:8000
cd C:\ERP\wellserve-erp\modules\operations\trs\backend         ; python app.py      # API  http://localhost:8001/api/health
cd C:\ERP\wellserve-erp\modules\operations\trs\tpt-job-order   ; python server.py   # TPT  http://localhost:8002
```
Zaroori: Python 3.9+ (3.12/3.13 behtar), `pip install lxml`, LibreOffice (`$env:SOFFICE="C:\Program Files\LibreOffice\program\soffice.exe"` agar na mile).

### Kaise kaam karta hai (print engine)
- `fill_template.py` / `fill_tpt.py`: original QA template (`.xlsx` / `.docx`) ke XML mein sirf cell values likhte hain (lxml), baqi sab (borders, logo, footer, print setup) untouched. `server.py` phir LibreOffice headless se PDF banata hai. `POST /print` JSON -> PDF.
- Web forms (`index.html`) template ke measurements par; `window.TPT.getData/setData/lock/addRow` hooks (auto-fill aur agents ke liye).

### DN (QAF-002) cell map (sheet 1)
`C1` Del No · `C5` Job No · `C7` Date (Excel serial) · `C9` Contact · `I5` Client · `I7` Rig · `I9` Well · `L5` Client Ref · `L7` Transport · `L9` Raised By ·
items rows 13-29: A Item, B Qty, C Serial, D Description (D:J merged), K Protectors, L Comments (L:M merged) · `C37` Checked by · `L36` Received by · `L37` Vehicle No · `C40` `=C7` (auto) ·
`K13` formula (`=B13*2`) hataya, `calcChain.xml` hataya. Time (`L39:M40`) khali.

### DN extras (inventory link, numbering, keys)
- `server.py`: `GET /api/serial?q=` (serial -> category/description, `trs_mpi`, **read-only**, exact match, `NN`/`?` ignore, identical rows ek hi baar), `GET /api/numbers?job=` (preview), `POST /print` ke kamyab hone par numbers `dn_numbers.json` mein save.
- Database login: `PGPASSWORD` environment variable (file mein nahi). DSN badalna ho to `ERP_MPI_DSN`. Driver: `pip install "psycopg[binary]"`. Launcher: `start_dn.ps1`.
- Description = `equipment_description` + `size` [ASSUMPTION]. Aap ka badla hua text tab tak safe hai jab tak doosra serial na likhein.
- `dn_numbers.json`: `{"last_job": {"11-26": N}, "dn_count": {"11-26/0001": k}}`. Job code 11 `JOB_CODE` mein.
- Failure par browser mein `/api/serial` ka `reason` dikhta hai (sirf isi PC par).
- **Description ab `keyword` column se aati hai** (khali ho to `equipment_description` + size).
- **Save** (`POST /save`): (1) `stock_movements` mein har inventory-tool ki 'issue' line (`source='dn'`, `reference_no` = Del No; wohi Del No dobara save ho to purani lines replace); (2) `trs.jobs` mein row add/update (`save_job`). Do alag databases hain, is liye ek fail ho to doosra roll back nahi hota; form mein bada result box (hara/lal) dikhata hai. `trs.jobs` update par khali values purana data nahi mitati; `date_of_delivery` job ke **pehle DN** ki date rehti hai.
- **Equipment pehchan** (`classify`, sirf DN ki Description se): `jam` -> jam_no; `fms` / flush mounted spider -> fms_no; `spider` -> spider_no; `power unit` / `hpu` / `power pack` -> power_unit_no; `tong` (power tong bhi) -> tong_no. Value = us row ka **Serial No** (kai hon to comma se). Parts (`dies`, `segment`, `insert`, `jaw`, `pad`, `cassette`, `grip`) kisi column mein nahi jate [ASSUMPTION].
- **Download ▾**: `POST /print` (PDF) aur `POST /xlsx` (bhara hua QAF-002 Excel); file ka naam `DN_11-26-0001-1.pdf/xlsx`. Dono kamyab hone par Job/Del No ka number save hota hai.
- **Viewer pages (sirf parhna):** `GET /saved` (DN se save hui inventory lines), `GET /jobs` (`trs.jobs`, asli Excel headings ke saath). `ERP_TRS_DSN` se `trs` database ka DSN badal sakte hain (default `host=localhost dbname=trs user=postgres`).
- DN bar ke buttons: Save, Saved DNs, TRS Jobs, New Job No., Next DN (same job), Clear form, Browser preview, Print (official PDF), Download.

### TPT (QAF-034) table map (document.xml, pehla table)
Rows 0-4: cell[1]=Client, Client Contact, Instruction Ref, RIG, Well; cell[4]=Date, Request No, Job No, Transporter, Vendor Contact.
Row 6 = header row; rows 7-11 = 5 trip rows (cells: SR, Trip Date, Trip Type, Driver, Vehicle, Route, Elapsed, Initiated/Approved).
Trips 6+: page-break paragraph + naya table (header row + trip rows copy), 8 rows/page, Special Note aakhri page par.

### TRS database schema (`trs\database\schema.sql`)
```sql
-- TRS department database (SQLite). Single table: the TRS job register.
-- Same 49 headings, same order as the Excel sheet. Nothing is linked to any other table yet.
-- Every column is TEXT for now (entry formats not confirmed); types can be tightened later.

CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_no TEXT NOT NULL UNIQUE,  -- JOB #
  job_size TEXT,  -- JOB SIZE
  customer TEXT,  -- CUSTOMER
  rig_name TEXT,  -- RIG NAME
  well_no TEXT,  -- WELL #
  st_dt_no TEXT,  -- ST # / DT #
  power_unit_no TEXT,  -- POWER UNIT#
  tong_no TEXT,  -- TONG #
  fms_no TEXT,  -- FMS #
  spider_no TEXT,  -- SPIDER #
  chrome_standard TEXT,  -- CHROME/ STANDARD
  po_contract_no TEXT,  -- PO # / CONTRACT#
  jam_no TEXT,  -- JAM#
  erat_order_no TEXT,  -- ERAT ORDER #
  date_of_delivery TEXT,  -- DATE OF DELIVERY
  erat_dn_no TEXT,  -- ERAT DN #
  date_of_return TEXT,  -- DATE OF RETURN
  no_of_joints TEXT,  -- NO. OF JOINTS
  length_of_tubuler TEXT,  -- LENGTH OF TUBULER
  trajectory TEXT,  -- TRAJECTORY ( HORI/VERT )
  tubuler_weight TEXT,  -- TUBULER WEIGHT
  job_type TEXT,  -- JOB TYPE
  optimum_torque TEXT,  -- OPTIMUM TORQUE
  connection_type TEXT,  -- CONNECTION TYPE
  casing_tubing_grade TEXT,  -- CASING/ TUBING GRADE
  average_joints_per_hour TEXT,  -- AVERAGE JOINTS PER HOUR
  total_job_time TEXT,  -- TOTAL JOB TIME (RIG UP TO RIG DOWN)
  equipment_rig_up_time TEXT,  -- EQUIPMENT RIG UP TIME
  equipment_rig_down_time TEXT,  -- EQUIPMENT RIG DOWN TIME
  tubular_transfer TEXT,  -- TUBULAR TRANSFER
  net_job_time TEXT,  -- NET JOB TIME (EXCLUDE CIR TIME)
  total_circulating_time TEXT,  -- TOTAL CIRCULATING TIME
  supervisor TEXT,  -- SUPERVISOR
  tong_operator_1 TEXT,  -- TONG OPERATOR 1
  tong_operator_2 TEXT,  -- TONG OPERATOR 2
  jam_operator_1 TEXT,  -- JAM OPERATOR 1
  jam_operator_2 TEXT,  -- JAM OPERATOR 2
  stabber_1 TEXT,  -- STABBER 1
  stabber_2 TEXT,  -- STABBER 2
  technician_trainee TEXT,  -- TECHNICIAN / TRAINEE
  personnel_attitude_experience TEXT,  -- PERSONNEL ATITUDE & EXPERIENCE
  safety_practice_performance TEXT,  -- SAFETY PRACTICE AND PERFORMANCE
  equipment_appearance_conditions TEXT,  -- EQUIPMENT APPEARANCE AND CONDITIONS
  equipment_performance TEXT,  -- EQUIPMENT PERFORMANCE
  service_support_from_operation_base TEXT,  -- SERVICE AND SUPPORT FORM OPERATION BASE
  performance_rating TEXT,  -- PERFORMANCE RATING
  client_evaluation_comments TEXT,  -- CLIENT EVALUATION COMMENTS
  file_send_to_ac TEXT,  -- File Send to A/C
  po_no TEXT,  -- PO No#
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

### TRS API (`trs\backend\app.py`, port 8001)
`GET /api/health` · `GET /api/jobs?q=&limit=&offset=` · `POST /api/jobs` (job_no zaroori, unique) · `GET /api/jobs/{job_no}` · `PUT /api/jobs/{job_no}`. Unknown field reject, saare columns TEXT.

### File manifest (auto: `python docs\erp_doc.py manifest`)

<!-- MANIFEST:START -->
Scanned 2026-11-16 11:40 - 49 files (databases, PDFs, zips excluded)

| File | Bytes | Modified | SHA256 |
|---|---|---|---|
| `.gitignore` | 68 | 2026-11-03 16:38 | 6613b53be6 |
| `docs/erp_doc.py` | 3051 | 2026-11-03 10:15 | 18d24615a6 |
| `modules/operations/trs/README.md` | 704 | 2026-10-31 06:02 | 119a796692 |
| `modules/operations/trs/start_all.bat` | 418 | 2026-11-02 03:57 | 9797075325 |
| `modules/operations/trs/backend/app.py` | 5292 | 2026-10-31 06:02 | 5e49e13470 |
| `modules/operations/trs/database/job_fields.json` | 3419 | 2026-10-31 06:02 | 8515df2bca |
| `modules/operations/trs/database/schema.sql` | 2653 | 2026-10-31 06:02 | a7014e5fe2 |
| `modules/operations/trs/database/postgres/01_create_trs.sql` | 7445 | 2026-11-03 15:46 | e591201027 |
| `modules/operations/trs/database/trs_mpi/01_create_trs_mpi.sql` | 12690 | 2026-11-04 04:07 | e4625ad475 |
| `modules/operations/trs/database/trs_mpi/02_load_mpi_data.sql` | 286841 | 2026-11-04 04:08 | 287ded73c6 |
| `modules/operations/trs/database/trs_mpi/README.md` | 1561 | 2026-11-04 04:09 | 318baa2fba |
| `modules/operations/trs/database/trs_mpi/TRS_Inventory__MPI_.xlsx` | 377929 | 2026-11-04 04:08 | 4cc73e429e |
| `modules/operations/trs/database/trs_mpi/build_mpi_data.py` | 8444 | 2026-11-04 04:08 | 76e22eef85 |
| `modules/operations/trs/database/trs_mpi/import_report.md` | 5734 | 2026-11-04 04:08 | 9adea0c199 |
| `modules/operations/trs/delivery-ticket/QAF-002_template.xlsx` | 41986 | 2026-10-30 15:57 | 96e7af0093 |
| `modules/operations/trs/delivery-ticket/README.md` | 1563 | 2026-10-30 15:59 | 9731622c81 |
| `modules/operations/trs/delivery-ticket/dn_numbers.json` | 204 | 2026-11-13 16:27 | 9cc09075ac |
| `modules/operations/trs/delivery-ticket/fill_template.py` | 3857 | 2026-10-30 15:57 | f94c61851b |
| `modules/operations/trs/delivery-ticket/index.html` | 73034 | 2026-11-11 15:53 | 96419497a0 |
| `modules/operations/trs/delivery-ticket/sample.json` | 540 | 2026-10-30 15:57 | 8297c36e30 |
| `modules/operations/trs/delivery-ticket/server.py` | 47178 | 2026-11-11 16:07 | 5207760834 |
| `modules/operations/trs/delivery-ticket/start_dn.ps1` | 718 | 2026-11-04 14:19 | ee24ecbd66 |
| `modules/operations/trs/mpi-viewer/mpi_viewer.py` | 13173 | 2026-11-13 09:12 | df26bbc258 |
| `modules/operations/trs/mpi-viewer/mpi_viewer.py.bak` | 12329 | 2026-11-12 10:17 | 813d00c78d |
| `modules/operations/trs/mpi-viewer/start_mpi_viewer.ps1` | 364 | 2026-11-11 11:15 | 2b91da073c |
| `modules/operations/trs/qaf-11-forms/README.md` | 1096 | 2026-11-14 16:40 | 716d4424b4 |
| `modules/operations/trs/qaf-11-forms/build_forms.py` | 8303 | 2026-11-14 16:40 | 57a157ba11 |
| `modules/operations/trs/qaf-11-forms/form.html` | 4742 | 2026-11-16 06:11 | c8d903bf4e |
| `modules/operations/trs/qaf-11-forms/geom.py` | 1612 | 2026-11-13 16:33 | d35ddd3a67 |
| `modules/operations/trs/qaf-11-forms/print_overlay.py` | 1993 | 2026-11-16 06:18 | ef4b456c73 |
| `modules/operations/trs/qaf-11-forms/qaf11_server.py` | 2701 | 2026-11-16 06:11 | 35c992bfa1 |
| `modules/operations/trs/qaf-11-forms/start_qaf11.ps1` | 209 | 2026-11-14 16:40 | f85b3f310f |
| `modules/operations/trs/qaf-11-forms/assets/bg_CT.svg` | 416439 | 2026-11-14 16:40 | 17872eed76 |
| `modules/operations/trs/qaf-11-forms/assets/bg_OR.svg` | 611969 | 2026-11-14 16:40 | effca2d586 |
| `modules/operations/trs/qaf-11-forms/assets/bg_ST.svg` | 529186 | 2026-11-14 16:40 | 3c5e4dec69 |
| `modules/operations/trs/qaf-11-forms/assets/forms.json` | 60368 | 2026-11-14 16:40 | 823ecfc514 |
| `modules/operations/trs/tpt-job-order/QAF-034_template.docx` | 44680 | 2026-10-31 06:39 | f300b0778b |
| `modules/operations/trs/tpt-job-order/README.md` | 1992 | 2026-11-02 03:57 | 62cd8eaf2a |
| `modules/operations/trs/tpt-job-order/fill_tpt.py` | 5094 | 2026-11-02 03:56 | d6cc034241 |
| `modules/operations/trs/tpt-job-order/index.html` | 43459 | 2026-11-02 03:57 | 4110720724 |
| `modules/operations/trs/tpt-job-order/sample.json` | 813 | 2026-10-31 06:39 | 387dddf1b6 |
| `modules/operations/trs/tpt-job-order/server.py` | 1975 | 2026-10-31 06:39 | c9770af437 |
| `modules/operations/trs/vendor-portal/inspection_items.py` | 20124 | 2026-11-13 10:06 | 72de050c78 |
| `modules/operations/trs/vendor-portal/inspection_items.py.bak` | 20124 | 2026-11-13 10:06 | 72de050c78 |
| `modules/operations/trs/vendor-portal/inspection_link.py` | 16258 | 2026-11-13 10:06 | 615160be1f |
| `modules/operations/trs/vendor-portal/start_vendor.ps1` | 1158 | 2026-11-10 13:08 | a800fa1e67 |
| `modules/operations/trs/vendor-portal/vendor_server.py` | 37497 | 2026-11-13 15:12 | 5c4a70afb4 |
| `modules/operations/trs/vendor-portal/vendor_server.py.bak` | 33023 | 2026-11-10 12:24 | 25f0a6b182 |
| `modules/operations/trs/vendor-portal/wrong_vendor_server_copy.py` | 27846 | 2026-11-11 15:54 | fe3f44fc8b |
<!-- MANIFEST:END -->

---

## 21. Jo masle pehle aaye (dobara na ho)

- Zip extract karne par extra `erp-print\erp-print` folder ban gaya; terminal us folder mein hona chahiye jahan `server.py` hai.
- `Move-Item` tab fail hua jab manzil ke folders pehle bane hi nahi the: pehle folders banayein (poore path se).
- Schema badalne par purani `database\trs.db` delete karein, warna nayi table nahi banti.
- Project ko OneDrive Desktop ki jagah `C:\ERP` mein rakhein.
- DN ka folder kabhi `trs1\delivery-ticket` mein tha; ab sab `trs\` ke andar rakhna hai (`start_all.bat` isi par chalta hai).
- User ka Downloads folder `C:\Users\ikhan\Downloads`; Claude ki files kabhi `files.zip` ke andar aati hain.
- `erp_doc.py` hamesha project folder se chalayein: `cd C:\ERP\wellserve-erp` phir `python docs\erp_doc.py ...` (`C:\ERP` se chalane par file nahi milti).
- DN mein `inventory unavailable`: `PGPASSWORD` server wale **usi terminal** mein set hona chahiye (single quotes mein); purana server port 8000 par chal raha ho to pehle band karein (`Get-NetTCPConnection -LocalPort 8000`). `PGPASSWORD` mein purani/nakli value reh jaye to `Remove-Item Env:PGPASSWORD`. `start_dn.ps1` yeh sab sambhalta hai.
- Browser mein nayi `index.html` ke liye Ctrl+F5.
- `server.py` badalne ke baad server **dobara start** karna parta hai (purana band: `Get-NetTCPConnection -LocalPort 8000 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }`). Save ke result box mein 'This server.py is OLD' aaye to yehi masla hai.
- Save par inventory mein kuch na jaye to: tools haath se likhe hon (serial likh kar list se na chune hon). Result box wajah batata hai.
- pgAdmin ki window na khule to `Get-Process pgAdmin4 | Stop-Process -Force` aur Start menu se kholein; ya `http://localhost:8000/saved` aur `/jobs` use karein.

---

## 22. Open questions

Section 15 dekhein. Sab se pehla: TRS ke "3 databases" ka matlab. Aur: DN ke duplicate serials ka hal, Description mein size chahiye ya nahi, `dn_numbers.json` ka starting number.

---
*Is document ko har step par update karte rahein (`erp_doc.py`). Naya Claude isi se shuru karega.*
