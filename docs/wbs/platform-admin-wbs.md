# WBS — Platform Admin (Legacy/Combined Reference)

**Note:** This is the monolithic role now decomposed into specialized roles. This WBS serves as a reference for the combined capabilities before the split.

---

## Decomposition Map

| Domain | New Owning Role | WBS File |
|--------|-----------------|----------|
| PA-VER (verification) | Verification / KYC Reviewer (24) | verification-kyc-reviewer-wbs.md |
| PA-MOD (moderation) | Content Moderator (25) | content-moderator-wbs.md |
| PA-DIS (dispute decisions) | Dispute Mediator (26) | dispute-mediator-wbs.md |
| PA-DIS-04 (refund execution) | Finance / Payout Ops (28) | finance-payout-ops-wbs.md |
| PA-FRD (fraud) | Fraud / T&S Analyst (27) | fraud-ts-analyst-wbs.md |
| PA-SYS + PA-REL (config + scoring) | Super Admin / Config (36) | super-admin-config-wbs.md |
| PA-PRI (privacy/compliance) | Compliance Officer (29) | compliance-officer-wbs.md |
| PA-MON (aggregate monitoring) | Data Analyst (35) | data-analyst-wbs.md |
| PA-MON (operational health) | Engineering On-Call (34) | engineering-on-call-wbs.md |
| PA-AUD (audit log read) | Read-Only Auditor (37) | read-only-auditor-wbs.md |
| PA-SEC (provisioning) | Super Admin / Config (36) | super-admin-config-wbs.md |

---

## Combined Capabilities (Pre-Split)

### Admin Access & Security (PA-SEC-01, PA-SEC-02) → SA-SEC-01/02/03
### Verification (PA-VER-01..04) → VKR-01..06
### Content Moderation (PA-MOD-01..04) → MOD-01..07
### Review Integrity (PA-REV-01..03) → Super Admin + Content Moderator
### Fraud Defense (PA-FRD-01..05) → FRD-01..08
### Dispute Mediation (PA-DIS-01..04) → DM-SCOPE-01, DM-MED-01/02, DM-DEC-01/02, DM-TOOL-01
### System Configuration (PA-SYS-01..06) → SA-PLAN-01/02, SA-ESC-01, SA-VERT-01, SA-MSG-01
### Reliability Scoring (PA-REL-01..04) → SA-REL-01/02/03
### Privacy & Compliance (PA-PRI-01..04) → CMP-00..08
### Monitoring (PA-MON-01..04) → DA-01..06 + ENG-01..08
### Audit (PA-AUD-01) → CMP-05 (retention) + AUD-01 (read)

---

## Key Separation-of-Duties Rules

1. Dispute **decision** (26) ≠ refund **execution** (28)
2. Fraud **investigation** (27) ≠ resolution (escalated)
3. Reliability **config** (36) ≠ dispute **mediation** (26)
4. **The courier is an integration, never a Pulse actor**
5. No role can edit or delete audit entries
6. Money movement is single-owner (Finance, 28)
7. Fee % is env-var governed, never a UI toggle
