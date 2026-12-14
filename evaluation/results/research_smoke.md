# Research customization smoke tests

Run on 2026-12-10 with Gemini 3.5 Flash-Lite, high thinking and high media resolution. The browser smoke used deterministic stand-ins. The live observations below are individual outcomes, not an expert-labelled benchmark.

| Image | Standard Gemini | Research-Enhanced Gemini | Review notes |
| --- | --- | --- | --- |
| Public dark bunch on a palm | Ripe, attached to tree | Unripe, attached to tree | Both lacked maturity evidence beyond colour/damage according to backend checks. The photograph's published title describes it as ripe. That caption is not independent expert grading. The first baseline call received a transient server error and a retry completed. |
| Orange-red crop from the user's earlier screenshot | Not part of the paired run | Ripe, harvest status unknown, requires inspection | Flagged weak maturity evidence and one unsupported readiness evidence ID. |
| Public harvested bunch pile | Not part of the paired run | Research class unknown, already harvested, readiness not applicable | Flagged unsupported disease evidence and counting ordinary stalk/detachment evidence as damage. |
| Published older feeding-damage example | Abnormal, retained fruitlet damage, no natural detachment visible, requires inspection | Abnormal, retained fruitlet damage, no natural detachment visible, not ready | The grounded response had no backend flags in this run; the base response had stalk and maturity-evidence flags. Both preserved the distinction from natural shedding. |

- 28 unit tests passed, including source-aware evidence, classification, Cloud JSONL, held-out leakage protection, and coverage metrics.
- Streamlit rendered with Research-Enhanced selected by default. The mocked interface required verification before dispatching a few-shot request and rendered its returned research class and reference ID.
- Gemini's API listed Hydrogen, 3.8 Flash, 3.6 Flash, and 3.5 Flash-Lite as generation-capable for the existing key. The live comparison used Flash-Lite.
- ScienceDB returned permission denied for anonymous V3 file access. The reported archive counts, independent five-class holdout, live verified-reference runs, and any training-job score remain pending.
- Google Cloud Application Default Credentials could not be loaded. The create command ran in preview mode only; no cloud tuning job or endpoint was created.

[Dark-bunch image](https://commons.wikimedia.org/wiki/File:Ripe_Oil_Palm_Fruits_on_a_Palm_Tree_(Elaeis_guineensis).jpg) · [Harvested example](https://commons.wikimedia.org/wiki/File:Palm_Fruit_Bunches.jpg) · [Published damage example, Figure 3](https://theplanter.com.my/wp-content/uploads/2022/09/Application-Methods-of-Coumatetralyl-Baits-to-Control-Rattus-rattus-diardii-in-High-Infestation-Areas-March-2021.pdf#page=4)
