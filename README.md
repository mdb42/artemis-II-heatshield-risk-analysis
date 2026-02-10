# Artemis II Heat Shield Risk Analysis

An independent, first-principles assessment of the Artemis II heat shield safety case, based entirely on publicly available sources.

## The Problem

Artemis I (December 2022, uncrewed) returned from lunar orbit at ~11 km/s and experienced unexpected heat shield damage. Large sections of the Avcoat ablative char cracked and broke away during reentry. NASA's root cause investigation (December 2024) determined that pyrolysis gases generated during ablation could not vent through the low-permeability Avcoat. A contributing factor: the actual flight heating rates were lower than those used in pre-flight ground testing. Higher heating rates in ground tests allowed char to form and ablate normally, releasing gas pressure as expected. The less severe heating during actual reentry slowed char formation while still generating gases within the material, allowing internal pressure to build. During the skip-up phase — when the capsule climbed back to higher altitude — external pressure dropped while internal gas pressure persisted. The resulting pressure differential cracked the char.
<!-- VERIFY: heating rate detail against NASA root cause page (Dec 6, 2024) -->

NASA confirmed that regions of the Artemis I shield that happened to be permeable survived without damage, while impermeable regions cracked and spalled.
<!-- VERIFY: permeable vs. impermeable survival against NASA root cause page -->

**NASA's mitigation for the crewed Artemis II:** switch from skip entry to a direct (lofted) entry profile, eliminating the skip-up pressure reversal that triggered the cracking. NASA has characterized this as subjecting the heat shield to "more stress but for far less time." No hardware modifications were made to the heat shield in response to the anomaly.
<!-- VERIFY: "more stress but for far less time" quote — attributed to NASA via Scientific American, Feb 2026. Confirm exact source. -->
<!-- VERIFY: confirm "no hardware modifications" is accurate. The shield was built and installed before Artemis I flew. -->

**The complication:** the Artemis II heat shield was manufactured with lower permeability than Artemis I's. According to Independent Review Team member Danny Olivas, the Artemis I shield had approximately 6% permeable surface area — and those permeable areas survived intact. The Artemis II shield has essentially 0% permeable surface area. This resulted from manufacturing choices made before Artemis I flew, before permeability was identified as the critical variable.
<!-- VERIFY: Olivas interview — source, exact phrasing, whether "6%" and "0%" are his words or paraphrase. Verify manufacturing timeline. -->

The entire Artemis II shield surface is in the material category that failed on Artemis I. The trajectory change must compensate entirely for a material property that works against it.

## What This Analysis Examines

Whether the trajectory-based mitigation is robust to:
- The uncertainties in a mission profile never flown at lunar return velocity
- A heat shield with degraded venting capacity relative to the one that was damaged
- The coupling between trajectory dispersions and heat shield performance

## Repository Structure

```
├── README.md
├── sources.md                # Annotated source list
├── sources/                  # Full source documents where available
├── models/
│   ├── pi_framework.py       # Venting stress parameter Π(γ, k)
│   ├── entry_sensitivity.py  # Entry corridor and FPA sensitivity
│   └── coupled_risk.py       # Coupled risk surface visualization
└── figures/                  # Generated plots
```

## Key Findings

*All findings below are subject to source verification in progress.*

### What public sources establish

- The entry corridor at lunar return velocity is narrow: on the order of a few tenths of a degree of flight path angle (FPA).
<!-- VERIFY: corridor width from NTRS 20140004224 -->
- The ballistic lofting boundary sits at roughly −5.4° to −6.2° depending on entry geometry.
<!-- VERIFY: Rea et al. 2016, NTRS 20160001438 -->
- Artemis I entered at γ ≈ −5.664°, near this boundary, consistent with its skip-entry design.
<!-- VERIFY: AAS 24-174, NTRS 20240000024 -->
- NASA's GN&C architecture targets EI flight path angle dispersions of ~0.12° (3σ), with ~20 m/s allocated for mid-course corrections.
<!-- VERIFY: Woffinden et al. AAS 23-062, Figure 4 -->

### What the models show

- **Permeability dominates the risk.** A one-decade reduction in char permeability increases the venting stress parameter Π by 10×. A full degree of FPA change shifts Π by roughly 50%. The risk surface is controlled by the material property, not trajectory precision.
- **The risk is asymmetric in FPA.** Shallower entry angles are worse for the char-loss failure mode — lower external pressure and longer heating duration increase Π — even though peak heat flux decreases. Steeper angles threaten through different mechanisms but reduce char-loss risk.
- **The "lofted direct entry" is a guidance-controlled trajectory.** At lunar return velocity with full lift-up, simplified models show skip-out across a wide range of entry angles. The actual profile requires active bank-angle modulation, meaning the pressure history depends on guidance performance, not just the entry state.
- **Under nominal GN&C performance, trajectory dispersions have negligible effect on Π** (~5% for a 3σ excursion). Dangerous FPA deviations require off-nominal events.

### What cannot be determined from public data

- The actual permeability of either heat shield
- The Artemis II nominal entry flight path angle
- The margin between nominal FPA and the loft/skip boundary
- The content of the redacted Independent Review Team report

### The structural finding

The safety argument is a chain: TLI accuracy → mid-course corrections → entry state → guidance-controlled trajectory → pressure/heating profile → venting keeps pace with gas generation → shield survives. Each link carries uncertainty. Whether the chain is robust or fragile depends on parameters that are not publicly available.

## Running the Code

```bash
pip install numpy matplotlib scipy
python models/pi_framework.py
python models/entry_sensitivity.py
python models/coupled_risk.py
```

Figures are saved to `figures/`.

## Sources

See [sources.md](sources.md) for the annotated source list.

## Author

Matthew Branson — graduate student, Missouri State University (MS Interdisciplinary Studies: Data Science + Technical Writing). No affiliation with NASA, Lockheed Martin, or any Artemis program contractor.

Computational work conducted with assistance from Claude (Anthropic) and ChatGPT (OpenAI). All AI-assisted analysis was independently verified against primary sources.