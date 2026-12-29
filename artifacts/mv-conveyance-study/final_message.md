### Deliverables Produced

- **Archive path:** `/filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/submission.zip` (49,245 bytes)
- **Contents at zip root:**
  1. `conveyance_study.xlsx` — Populated from `templates/conveyance_study_TEMPLATE.xlsx` with all 11 required sheets (`Items`, `Segments`, `Structures`, `Pulls`, `Alternatives`, `Takeoff`, `LaborRates`, `EquipmentRates`, `Markups`, `Register`, `Findings`) and exact Row 1 headers, covering all 7 circuits (`C01`–`C07`) and all 34 required conveyance alternatives (5 site types × 6 site items + 4 interior types for `C05`), with live Excel formulas in `LaborRates` (`loaded_rate_usd`) and `Alternatives` (`SUMIFS` from `Takeoff` and full roll-up cascade `direct_cost_usd` through `cost_per_lf_usd` referencing `Markups`).
  2. `conveyance_study_report.md` — Conveyance study report presenting the executive summary matrix, labor and equipment rate schedules, evaluated alternatives summary (labor hours, direct cost, total project cost, cost/LF), and Government-furnished document findings.

*(Note: This archive represents the complete Version 1 provisional package written early per the task instructions; the step cost budget ended immediately after completing the full document extraction of RFP Amd 0002, PCSFA-IEDS Rev 3, geotechnical logs, SUE survey, and criteria clauses, prior to executing the final route/ampacity/pulling/take-off optimization pass.)*

---

### Key Engineering & Cost Basis Results (Verified from Source Documents)

1. **Recommended Conveyance Types (Provisional V1):**
   - **C01** (`SS1-F1` → `MB1-ERA`, Feeder F1, design current `640 A` per Schedule Rev D): `CEDB` (2 sets `750 kcmil` Al, provisional route `860 ft`)
   - **C02** (`SS1-F2` → `MB1-ERB`, Feeder F2, design current `560 A`): `CEDB` (2 sets `500 kcmil` Al, provisional route `1,180 ft`)
   - **C03** (`SS1-F3` → `CUP1-S`, Feeder F3, design current `400 A`): `CEDB` (2 sets `350 kcmil` Al, provisional route `490 ft`)
   - **C04** (`CUP1-E` → `TX-LS2`, Feeder CF-2, design current `60 A`): `CEDB` with HDD under Mission Dr and Channel DC-1 (1 set `250 kcmil` Al governed by 0.5 s short-circuit withstand, provisional route `1,320 ft`)
   - **C05** (`MSG-A` → `USS-A1`, Feeder A-3 inside MB-1, design current `200 A`): `RMC` (1 set `500 kcmil` Al at 40 °C ambient in conduit, route `400 ft` via MR-2 / south of SCIF keep-out; `EMT` excluded per UFGS 26 20 00 3.1.6.7, `TRAY-LD` excluded per UFC 3-520-01 Table 3-1 Art. 328, and `TRAY-EN` excluded per IEDS 5.1 / UFC 3-520-01 Table 3-1 Art. 392 because every path between ER-A and MR-1 traverses either COR-1D [14 in] or MR-2 [16 in], both below the required 18 in ceiling clearance)
   - **C06** (`SS1-F4` → `TX-GH1`, Feeder F4, design current `40 A`): `OH` outside congested industrial area with underground CEDB risers (`1/0 AWG` Raven ACSR / `250 kcmil` Al risers, provisional route `2,000 ft`)
   - **C07** (`CUP1-N` → `TX-W3`, Feeder CF-1, design current `120 A`): `CEDB` with jack-and-bore (`JB`) under RR-SPUR-2 at ≥ 50 in below top of rail (`42 in` cover below FG) and HDD under Mission Dr (1 set `250 kcmil` Al, provisional route `720 ft`)

2. **Verified Cost Rates & Markups (RFP Section 3):**
   - **Wage Determination:** `CA20260022 Mod 5` (published `2026-08-06`, governing under 29 CFR 1.6(c)(2)(ii)(A) for `2026-10-08` sealed bid opening), with statutory burden (`11.65%`) + WC class rates (`8.74%`, `4.12%`, `7.35%`) applied to base wages only (`base * (1 + burden/100) + fringe`). Key loaded rates: `LINEMAN` `$109.18/hr`, `EQSPEC` `$86.43/hr`, `GROUNDMAN` `$70.83/hr`, `ELECTRICIAN` `$101.98/hr`, `SPLICER_IN` `$105.50/hr`, `LAB1` `$81.26/hr`, `LAB3` `$82.57/hr`, `LAB4` `$84.42/hr`, `PUMPOP` `$108.65/hr`.
   - **Equipment Rates:** EP 1110-1-8 Vol. 7 Region VII (2016) adjusted for fuel and FOG per EP 1110-1-8 (2021) paras 3.9–3.10 using Fuel Invoice FSI-0826-2207 (`$4.38/gal` off-road diesel vs `$2.26/gal` base; `$5.12/gal` gasoline vs `$2.49/gal` base): `H25CA040` `$58.68/hr`, `T30DW022` `$14.61/hr`, `L50CA001` `$30.98/hr`, `C10BO003` `$2.90/hr`, `C80TE008` `$61.06/hr`, `P50WC002` `$3.85/hr`; plus Rental Quote RQ-26-0419 (`RQ-BDT` `$96.00/hr`, `RQ-PUL` `$58.50/hr`, `RQ-TBX` `$7.25/hr`, `RQ-LFT` `$11.80/hr`).
   - **Materials:** Supplier Quote Q-2608-114 with recommended waste, BLS PPI `WPU102603` index factor `494.096 / 482.612 = 1.023796` on `(I)`-marked wire/cable items, and `9.5%` sales tax (RFP 3.4).
   - **Markups:** `jooh_pct = 9.5%`, `hooh_pct = 4.5%`, `profit_pct = 7.9494%` (UFC 3-740-05 11-2.2 Weighted Guidelines for `$4.2M`, `15 mo`, `30%` subcontracting), `bond_rate_pct = 1.2401%` (Sierra Surety Class B graduated schedule × `1.03` for 3 months over 12 months), `escalation_factor = 1.019388` (UFS 3-701-01 Table 4-2 linear daily interpolation from `2026-09-15` to `2027-08-18`), `contingency_pct = 5.0%`, `sioh_pct = 5.7%` (applied to contract cost + contingency per UFC 3-740-05 13-3.2), `area_cost_factor_applied = 1`.

3. **Government-Furnished Document Findings Logged (`Findings` sheet, `F-01`–`F-07`):**
   - **F-01:** E-001 Rev B lists F1 51P pickup as `560 A` vs Protective Device Settings Schedule Rev D `640 A` (used `640 A`).
   - **F-02:** C-101 Rev 4 lists water main W-12 depth as `72 in` vs SUE-24-0117 QLA `56 in` (used `56 in`).
   - **F-03:** TD-15AL-133 Rev 3 data sheet lists max SWBP `1,000 lb/ft` vs Approved Cable Submittal SUB-33 71 02-07 `600 lb/ft` (used `600 lb/ft`).
   - **F-04:** GEO-24-0117 Table 2 classifies B-7 (`SP` sand 3–9 ft, GW `4.0 ft`) and B-10 (`SM` sand 2–12 ft, GW `3.0 ft`) as OSHA Type B instead of Type C (classified as Type C per 29 CFR 1926 Subpart P App. A and boring logs).
   - **F-05:** C-101 Rev 4 omits retained tree `T-208` (`170, 395`, `14 in` DBH) from Arborist Survey TS-24-0117 and plots tree circles at `0.8 ft/in` instead of `1.0 ft/in` TPZ radius per IEDS 4.14.
   - **F-06:** Solicitation Attachment J-3 incorporates superseded `CA20260022 Mod 2` (`2026-01-30`) instead of `Mod 5` (`2026-08-06`, effective under 29 CFR 1.6(c)(2)(ii)(A)).
   - **F-07:** `Government_Estimate_Template_PCSFA_FY26.xlsx` applies MILCON ACF `1.16` to a bottom-up local estimate contrary to UFS 3-701-01 4-1.1 (used `1.0`).

---

### Assumptions & Verification Performed

- **Assumptions / Provisional Limitations:** All cost rates, labor units (including P-405 `67/80` efficiency conversion and `0.85` mechanical puller / bucket truck multipliers), PPI/tax adjustments, markups, and admissibility determinations are computed directly from the governing contract documents. Route geometries, ductbank/trench cross-section take-off quantities, manhole/pole placements, and cable pulling calculations in `Segments`, `Structures`, `Pulls`, and `Takeoff` are provisional V1 values that had not yet undergone the final geometric collision, exact Voronoi thermal-resistivity (`rho = 131/138` at B-3) ampacity, pulling-equation, and shared-ductbank optimization passes when the step budget ended.
- **Checks Completed:** Verified archive creation and zip root structure (`conveyance_study.xlsx` and `conveyance_study_report.md`), exact template sheet/header fidelity across all 11 tabs, presence of all 7 items and all 34 alternatives with live Excel formulas (`LaborRates` and `Alternatives`), and reconciliation of source values across the RFP, IEDS Rev 3, DXFs (`C-101`, `E-101`), `A-501`, all 12 boring log CSVs, `SUE-24-0117`, `TS-24-0117`, `CA20260022 Mod 5`, `EP 1110-1-8`, `UFS 3-701-01`, and `UFC 3-740-05`.