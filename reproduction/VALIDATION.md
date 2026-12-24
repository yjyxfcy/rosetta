# Local validation scope

The runtime and paper replay serve different purposes. The runtime includes post-study fixes. The replay keeps the original checks and uses a separate research adapter profile. Use the [reproduction guide](README.md).

| Check | Local observation |
|---|---|
| Standard task generation per model | 360 typesetting, 450 queries, 468 hardware, 450 shell |
| TN generation per model | 270 typesetting, 255 hardware, 270 shell |
| Research profile | Typst 18/18, SV 17/17 and Nushell 18/18 fixture gates. SQL smoke 18/18 on one task. |
| Current product profile | SQL smoke 18/18 and Typst 18/18, SV 17/17 and Nushell 18/18 fixture gates passed on a clean copy (tested Windows toolchain). No Typst native-gold fallback was needed. |
| Typesetting | Full 20-task isolation and prompt checks passed on the research profile. One saved P1 reference was translated and scored successfully. |
| Installation | Locked non-editable wheel built with cached dependencies. The installed-package suite passed 15/15. The Harness client status suite passed 65/65. |

On the tested Windows toolchain, a fresh clean copy of the current product profile completed `python scripts/prepare_replay.py --backend current --gates` with exit code 0: SQL smoke 18/18, then Typst 18/18, SV 17/17 and Nushell 18/18. Both outline cases (cov_p24_toc and cov_p30_toc) compiled independently from the native base and the delivered source. Neither needed the evaluator’s fallback. The PDF footnotes retained numbered links. The earlier figure-placeholder, structural-reference and projected SV assertion failures are no longer reproduced on this toolchain. The SV gate checks that the named concurrent assertion is present in the delivered SV and that the projected behavior simulation passes; named assertions protected as `@SV-PASSTHROUGH` comments are preserved for SV delivery, not executed in Verilog. These gates validate authored fixtures and scoring infrastructure, not a fresh model campaign or exact historical rates. Do not report archived scores as measurements of this runtime.

Additional checks used the standard reference solutions, without model calls. The current adapter converted all 20 Typst tasks from their full LaTeX sources. All 20 compiled and met every structural checklist item. The SV evaluator accepted all 26 Verilog reference solutions under its original sv_up pass criterion. The separate SV style checklist was complete for 24/26. S3 keeps a plain always block because another process also writes its output. I1 retains a plain always block after interface reconstruction. The original evaluator uses a structural check for interface designs when flat simulation is unavailable.

A focused regression run on the modified Typst and SV paths passed (141 Typst tests, 8 Verilog tests and 4 adapter regressions, run in separate suites). An earlier broad source-tree run had 317 passes, 5 errors in installation-dependent tests and 3 unavailable symbolic-link checks; all five errors were covered by the subsequent installed-package suite. The broad run was not repeated after the adapter fixes. A fresh model campaign, live Harness acceptance and complete historical trace reconstruction are outside this check.

The archived examples include test data such as HTTP logs, placeholder files and database fixtures. Keep the research data separate from runtime packaging. Check upstream redistribution permissions before publication.
