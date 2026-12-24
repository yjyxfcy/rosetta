# Third-party notices

Rosetta is licensed under the GNU General Public License, version 3 or (at
your option) any later version; see `LICENSE`. The Python runtime dependencies
are installed as separate distributions and remain under their respective
licenses. This repository does not bundle their source code or the external
converter executables.

| Dependency | Use | License in the reviewed distribution | Upstream |
|---|---|---|---|
| `bashlex` (0.18) | Bash parsing for the experimental Bash/Nushell adapter | GPLv3 or later | [idank/bashlex](https://github.com/idank/bashlex) |
| `mcp` (1.30.0) | MCP server SDK | MIT in the reviewed wheel metadata; check the installed distribution for its applicable notices | [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) |
| `prqlc` (0.13.14) | PRQL compiler binding | Apache-2.0 | [PRQL/prql](https://github.com/PRQL/prql) |
| `sqlglot` | SQL parsing and transformation | MIT | [tobymao/sqlglot](https://github.com/tobymao/sqlglot) |

The Bash/Nushell adapter uses the separately installed GPLv3-or-later
`bashlex` package. Its upstream license remains applicable to that dependency.
The Apache-2.0 `prqlc` dependency is compatible with GPLv3 distribution.
Anyone redistributing an installation or a combined application should review
the license terms and notices for the exact dependency versions they include.
Transitive Python dependencies have their own notices as well.

External tools such as Tylax, Pandoc, Typst, `sv2v`, and Nushell are not
included. Install them from their maintainers and follow their respective
licenses.

## Spider 1.0

The Spider-derived data in this distribution and our adaptations of those data are licensed under [Creative Commons Attribution-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/). The software license does not replace these terms. See the [legal code and warranty disclaimer](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en).

**Source and attribution.** [Spider 1.0](https://yale-lily.github.io/spider), Tao Yu, Rui Zhang, Kai Yang, Michihiro Yasunaga, Dongxu Wang, Zifan Li, James Ma, Irene Li, Qingning Yao, Shanelle Roman, Zilin Zhang and Dragomir Radev. [Spider, EMNLP 2018](https://aclanthology.org/D18-1425/). See also [Finegan-Dollak et al., ACL 2018](https://aclanthology.org/P18-1033/) and the source archive's README for upstream acknowledgments.

**Scope and changes.** We selected 23 development examples and two training examples (small_bank_1 and hr_1), adapted question wording, normalized SQL, generated PRQL equivalents, and prepared task prompts and schema excerpts. This notice covers the Spider-derived records embedded in the SQL benchmark under `evaluation/experiments/sql_prql_3cond/` (including the data literals in `benchmark/build_tasks.py` and `benchmark/tasks.py`), the corresponding `paper_benchmark/sql/` examples and related catalog data. Independent Rosetta program logic is licensed separately. No endorsement is implied.

**Database files.** SQLite databases are excluded. Use the [local restoration instructions](reproduction/README.md#restore-spider). Preserve original archive notices, including Alex Dekhtyar's CARS and AIRLINES documentation in the car_1 and flight_2 source folders. The AIRLINES documentation specifies conditions for redistribution. Do not include restored files in release archives.
