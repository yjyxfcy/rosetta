"""Execution invariant for the Bash/Nushell pair on course-assignment scripts.

Every script must either be refused with a message, or be delivered as Nushell
that really behaves like the Bash original. Behaviour is judged by running both
against the same fixture tree with the real interpreters and comparing stdout,
exit-status class and the files they leave behind -- never by reading the
adapter's own output.

The scripts are the shapes a Linux/scripting course assignment actually uses.
Windows line endings are normalised before comparing stdout, because Git Bash
and nu disagree about text-mode translation; that is a host property, not a
translation property.

Host `grep` defects
-------------------
Some `grep` builds abort (SIGABRT) when `-F` and `-i` are combined -- the GNU
grep 3.0 shipped inside Git for Windows is one of them. A crashed reference run
says nothing about the adapter, so the `-F -i` cases are handled separately:

* the reference run is made with a working GNU grep found on the same host
  (prepended on `PATH` for the bash child only) when one exists;
* otherwise the Nushell output is compared against the literal expected output
  for those two scripts, and the host-side comparison is reported as skipped
  instead of being silently weakened.

Every other script keeps the original byte-for-byte bash-versus-nu comparison.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rosetta_studio.core import experimental_pairs


PAIR_NAME = "Bash / Nushell (experimental)"

FIXTURES = {
    "data/access.log": "GET /index 200\nPOST /login 302\nGET /about 200\nPOST /logout 302\n",
    "data/other.log": "GET /health 200\nPUT /item 204\n",
    "data/other.txt": "dave\n",
    "data/other.csv": "name,location\nZoe,East\n",
    "data/remove_me/child.txt": "remove this tree\n",
    "data/remove_a.tmp": "remove a\n",
    "data/remove_b.tmp": "remove b\n",
    "data/only-remove.tmp": "only one match\n",
    "data/names.txt": "alice\nbob\ncarol\nalice\n",
    "data/scores.csv": "name,score\nalice,88\nbob,75\ncarol,92\n",
    "data/numeric.csv": "name,score\na,100\nb,8\nc,80\nd,75\n",
    "data/quoted.csv": 'name,location\nAlice,"North, West"\n\nBob,South\n',
    "data/records.tsv": "key\tvalue\nb\t2\na\t3\n",
    "data/no-final-newline.txt": "alpha\nbeta",
    "data/literal-patterns.txt": (
        "a.b\naxb\na*b\nab\n[warn]\nwarn\nliteral\\d\nliteral1\n"
        "ALPHA\nalpha\n"),
    "data/labels.csv": "name,tag\nAlice,[warn]\nBob,warn\n",
    "$file": "literal dollar-name file\n",
    "data/empty.txt": "",
}

SCRIPTS = {
    "for_list": 'for name in alice bob; do\n  echo "hi $name"\ndone',
    "for_brace_list": ('for name in {alice,bob,carol}; do\n'
                        '  echo "hi $name"\ndone'),
    "for_numeric_brace_range":
        'for n in {2..5}; do echo "$n"; done',
    "for_descending_numeric_brace_range":
        'for n in {5..1..2}; do echo "$n"; done',
    "grep_count": 'grep -c GET data/access.log',
    "grep_fixed_dot_is_literal": "grep -F 'a.b' data/literal-patterns.txt",
    "grep_fixed_brackets_are_literal":
        "grep -F '[warn]' data/literal-patterns.txt",
    "grep_fixed_over_csv_rows":
        "grep -F '[warn]' data/labels.csv",
    "grep_fixed_backslash_is_literal":
        "grep -F 'literal\\d' data/literal-patterns.txt",
    "grep_regex_backslash_survives_nu_string_parsing":
        "grep 'a\\.b' data/literal-patterns.txt",
    "grep_fixed_invert_count":
        "grep -F -v -c warn data/literal-patterns.txt",
    "grep_fixed_in_pipeline":
        "cat data/literal-patterns.txt | grep -F 'a*b' | wc -l",
    "grep_multiple_files": "grep GET data/access.log data/other.log",
    "grep_trailing_nonfile_operand":
        "grep GET data/access.log extra-operand",
    "grep_file_operand_after_pipeline_source":
        "cat data/names.txt | grep alice data/access.log",
    "wc_multiple_files": "wc -l data/access.log data/other.log",
    "wc_extra_flag_is_not_dropped": "wc -l -c data/access.log",
    "wc_unknown_positional_operand": "wc -l data/access.log extra-input",
    "wc_default_pipeline_is_not_misread_as_line_count":
        "cat data/access.log | wc",
    "sort_multiple_files": "sort data/names.txt data/other.txt",
    "sort_unknown_positional_operand": "sort data/names.txt extra-input",
    "head_multiple_files": "head -n 1 data/access.log data/other.log",
    "head_unknown_positional_operand":
        "head -n 1 data/access.log extra-input",
    "cut_multiple_files": "cut -d, -f2 data/scores.csv data/other.csv",
    "cut_unknown_positional_operand":
        "cut -d, -f2 data/scores.csv extra-input",
    "uniq_multiple_files": "uniq data/names.txt data/other.txt",
    "uniq_unknown_positional_operand":
        "uniq data/names.txt extra-input",
    "grep_invert": 'grep -v POST data/access.log',
    "awk_field": "awk -F, '{print $1}' data/scores.csv",
    "awk_delimiter_is_not_csv_parser": "awk -F, '{print $2}' data/quoted.csv",
    "grep_then_awk_uses_raw_csv_records":
        "grep Alice data/quoted.csv | awk -F, '{print $2}'",
    "grep_uses_raw_tsv_records": "grep a data/records.tsv",
    "grep_preserves_unterminated_input_line":
        "grep beta data/no-final-newline.txt",
    "cut_uses_raw_tsv_delimiter_semantics": "cut -f2 data/records.tsv",
    "awk_uses_raw_tsv_records": "awk -F'\\t' '{print $2}' data/records.tsv",
    "cut_uses_raw_csv_delimiter_semantics": "cut -d, -f2 data/quoted.csv",
    "cut_multi_character_delimiter_is_refused":
        "cut -d:: -f2 data/records.tsv",
    "wc_file_name_is_preserved": "wc -l data/quoted.csv",
    "wc_stdin_redirect_has_no_filename": "wc -l < data/quoted.csv",
    "wc_counts_newlines_not_unterminated_records":
        "wc -l data/no-final-newline.txt",
    "cat_pipe_wc_counts_original_newlines":
        "cat data/no-final-newline.txt | wc -l",
    "grep_pipe_wc_counts_output_lines":
        "grep beta data/no-final-newline.txt | wc -l",
    "cat_preserves_missing_final_newline": "cat data/no-final-newline.txt",
    "awk_numeric_csv_filter": "awk -F, '$2 >= 80 {print $1}' data/scores.csv",
    "awk_numeric_csv_less_than": "awk -F, '$2 < 80 {print $1}' data/scores.csv",
    "awk_numeric_csv_not_equal": "awk -F, '$2 != 88 {print $1}' data/scores.csv",
    "awk_numeric_csv_exponent": "awk -F, '$2 > 7.5e1 {print $1}' data/scores.csv",
    "awk_csv_header_guard": "awk -F, 'NR > 1 && $2 >= 80 {print $1}' data/scores.csv",
    "awk_csv_regex_filter": "awk -F, '$2 ~ /^[0-9]+$/ {print $1}' data/scores.csv",
    "awk_csv_string_equality": "awk -F, '$1 == \"alice\" {print $2}' data/scores.csv",
    "awk_quoted_numeric_csv_filter":
        "awk -F, '$2 >= \"80\" {print $1}' data/numeric.csv",
    "awk_quoted_numeric_csv_equality":
        "awk -F, '$2 == \"80\" {print $1}' data/numeric.csv",
    "cut_field": 'cut -d, -f2 data/scores.csv',
    "cut_variable_delimiter": 'delimiter=,\ncut -d"$delimiter" -f2 data/scores.csv',
    "cut_variable_field": 'field=2\ncut -d, -f"$field" data/scores.csv',
    "sort_unique": 'sort -u data/names.txt',
    "uniq_count_format": "uniq -c data/names.txt",
    "sort_then_uniq_count": "sort data/names.txt | uniq -c",
    "head_duplicate_count_options":
        "head -n 1 -n 2 data/access.log",
    "head_missing_count_is_refused": "head -n data/access.log",
    "tail_short_count_form": "tail -3 data/access.log",
    "tail_attached_count_form": "tail -n3 data/access.log",
    "tail_from_line_number": "tail -n +2 data/access.log",
    "tail_from_line_number_after_cat":
        "cat data/access.log | tail -n +2",
    "tail_duplicate_count_options":
        "tail -n 1 -n 2 data/access.log",
    "tail_mixed_line_and_byte_count":
        "tail -n 1 -c 2 data/access.log",
    "tail_multiple_files":
        "tail -n 1 data/access.log data/other.log",
    "sort_variable_key": 'key=2\nsort -k"$key" data/records.tsv',
    "file_variable": 'file="data/names.txt"\ncat "$file" | wc -l',
    "quoted_dollar_path_is_literal": 'file="data/names.txt"\ncat \'$file\'',
    "mkdir_path_variable": 'directory="out folder"\nmkdir -p "$directory"',
    "mkdir_quoted_dollar_is_literal": ('directory="out folder"\n'
                                       "mkdir -p '$directory'"),
    "cp_path_variables": ('source_file="data/names.txt"\n'
                          'target_file="out/names copy.txt"\n'
                          'mkdir -p out\ncp "$source_file" "$target_file"'),
    "mv_path_variables": ('source_file="data/names.txt"\n'
                          'target_file="data/names moved.txt"\n'
                          'mv "$source_file" "$target_file"'),
    "touch_path_variable": ('target_file="out/new file.txt"\n'
                            'mkdir -p out\ntouch "$target_file"'),
    "rm_path_variable": ('target_file="data/names.txt"\nrm "$target_file"'),
    "rm_unknown_flag_is_refused_or_modeled": "rm -v data/names.txt",
    "rm_capital_recursive_directory": "rm -R data/remove_me",
    "rm_combined_recursive_flags": "rm -fr data/remove_me",
    "rm_force_missing_file_is_silent": "rm -f data/not-present.txt",
    "rm_literal_glob_is_not_silently_treated_as_one_path":
        "rm data/remove_*.tmp",
    "cp_single_glob_match_is_refused":
        "mkdir -p out\ncp data/only-*.tmp out/copied.tmp",
    "mv_single_glob_match_is_refused":
        "mkdir -p out\nmv data/only-*.tmp out/moved.tmp",
    "touch_single_glob_match_is_refused": "touch data/only-*.tmp",
    "mkdir_single_glob_match_is_refused": "mkdir data/only-*.tmp",
    "truncate_path_variable": ('output_file="out/empty.txt"\n'
                                'mkdir -p out\n: > "$output_file"'),
    "redirect_path_variable": ('output_file="out/result.txt"\n'
                                'mkdir -p out\necho hello > "$output_file"'),
    "append_redirect_path_variable": ('output_file="out/result.txt"\n'
                                      'mkdir -p out\necho first > "$output_file"\n'
                                      'echo second >> "$output_file"'),
    "printf_redirect_path_variable": ('output_file="out/result.txt"\n'
                                       'mkdir -p out\nprintf \'%s\\n\' hello '
                                       '> "$output_file"'),
    "tee_path_variable": ('output_file="out/copied.txt"\n'
                          'mkdir -p out\ncat data/names.txt | tee "$output_file"'),
    "stdin_path_variable": ('input_file="data/names.txt"\n'
                            'wc -l < "$input_file"'),
    "redirect_quoted_dollar_is_literal": ('output_file="out/result.txt"\n'
                                          "echo hello > '$output_file'"),
    "variable_grep": 'needle=ERROR\ngrep "$needle" "data/app log.txt"',
    "variable_sed": 'needle=GET\nsed "s/$needle/POST/g" data/access.log',
    "head_tail": 'tail -n 2 data/access.log | head -n 1',
    "head_variable_count": 'count=2\nhead -n "$count" data/names.txt',
    "numeric_if": 'if [ 5 -gt 3 ]; then\n  echo "bigger"\nfi',
    "elif_chain": ('x=5\nif [ "$x" -gt 10 ]; then\n  echo big\n'
                   'elif [ "$x" -gt 3 ]; then\n  echo medium\nelse\n  echo small\nfi'),
    # Shapes the adapter currently refuses; they must stay honest refusals
    # rather than become silently different scripts.
    "command_substitution": 'echo "lines: $(wc -l < data/names.txt)"',
    "arithmetic_expansion": ('n=0\nwhile read -r line; do\n  n=$((n + 1))\ndone '
                             '< data/names.txt\necho "$n"'),
    "tr_pipeline": "tr 'a-z' 'A-Z' < data/names.txt",
    "sed_substitution": "sed 's/GET/FETCH/g' data/access.log",
    "test_file_size": 'if [ -s data/access.log ]; then\n  echo "non-empty"\nelse\n  echo "empty"\nfi',
}


def find_bash() -> str | None:
    found = shutil.which("bash")
    if found:
        return found
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidate = Path(program_files) / "Git" / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def find_nu() -> str | None:
    import os

    configured = os.environ.get("ROSETTA_NUSHELL")
    if configured and Path(configured).is_file():
        return configured
    return shutil.which("nu")


# `grep -F -i` aborts on some builds (Git for Windows ships a GNU grep 3.0 that
# does). A crashed reference run is a host defect, not an adapter result, so the
# reference is taken with another grep from the same machine when one works.
_REFERENCE_GREP: list[str | None] = []


def _grep_executables(bash: str) -> list[str]:
    """Every grep the bash on this machine resolves, in lookup order."""
    proc = subprocess.run(
        [bash, "-c", r'type -a grep | sed -n "s/^grep is //p"'],
        capture_output=True, timeout=60)
    names: list[str] = []
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        name = line.strip()
        if name and name not in names:
            names.append(name)
    return names


def _grep_survives_fixed_ignore_case(bash: str, executable: str) -> bool:
    """True when this grep handles `-F -i` without aborting."""
    try:
        proc = subprocess.run(
            [bash, "-c", 'printf "alpha\\nALPHA\\n" | "$1" -F -i alpha',
             "reference-probe", executable],
            capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def find_reference_grep(bash: str | None) -> str | None:
    """A grep on this host whose `-F -i` works, or None when there is none."""
    if bash is None:
        return None
    if not _REFERENCE_GREP:
        _REFERENCE_GREP.append(None)
        for executable in _grep_executables(bash):
            if _grep_survives_fixed_ignore_case(bash, executable):
                _REFERENCE_GREP[0] = executable
                break
    return _REFERENCE_GREP[0]


# Scripts that need `-F` and `-i` together, with the output a working grep
# prints for the fixture. The literal expectation keeps the Nushell run checked
# even on a host with no usable GNU grep.
FIXED_IGNORE_CASE_EXPECTED = {
    "grep -F -i alpha data/literal-patterns.txt": b"ALPHA\nalpha\n",
    "grep -F -i '[warn]' data/literal-patterns.txt": b"[warn]\n",
}


def prepare(root: Path) -> None:
    for name, content in FIXTURES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def run(command, cwd: Path):
    proc = subprocess.run(command, cwd=str(cwd), capture_output=True, timeout=120)
    return (proc.returncode, proc.stdout.replace(b"\r\n", b"\n"),
            proc.stderr.replace(b"\r\n", b"\n"))


def files_left(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file() and path.suffix not in (".sh", ".nu")}


class BashNushellCourseScriptTests(unittest.TestCase):
    def setUp(self):
        self.bash = find_bash()
        self.nu = find_nu()
        if not self.bash or not self.nu:
            self.skipTest("needs both bash and nu on this machine")
        self.pair = experimental_pairs()[PAIR_NAME]

    def execute(self, script: str, delivered: str):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        bash_root = work / "bash"
        nu_root = work / "nu"
        prepare(bash_root)
        prepare(nu_root)
        (bash_root / "s.sh").write_text(script + "\n", encoding="utf-8", newline="\n")
        (nu_root / "s.nu").write_text(delivered, encoding="utf-8", newline="\n")
        bash_rc, bash_out, bash_err = self.run_bash("s.sh", bash_root)
        nu_rc, nu_out, nu_err = run([self.nu, "s.nu"], nu_root)
        return (bash_rc, bash_out, bash_err, files_left(bash_root),
                nu_rc, nu_out, nu_err, files_left(nu_root))

    def run_bash(self, script_name: str, root: Path, executable: str | None = None):
        """Run a script under bash, optionally with a chosen grep as `grep`."""
        if executable is None:
            return run([self.bash, script_name], root)
        wrapper = (f'grep() {{ "{executable}" "$@"; }}; '
                   f'. ./{script_name}')
        return run([self.bash, "-c", wrapper], root)

    def test_every_script_is_refused_or_behaves_identically(self):
        for name, script in SCRIPTS.items():
            with self.subTest(script=name):
                delivered = self.pair.deliver(script + "\n")
                if not delivered.success:
                    self.assertTrue(" ".join(delivered.errors).strip(),
                                    f"{name} was refused without a reason")
                    continue
                (bash_rc, bash_out, bash_err, bash_files,
                 nu_rc, nu_out, nu_err, nu_files) = self.execute(
                    script, delivered.content)
                self.assertEqual(nu_out, bash_out,
                                 f"{name} printed different output\n{delivered.content}")
                self.assertEqual(nu_err, bash_err,
                                 f"{name} wrote different diagnostics\n{delivered.content}")
                self.assertEqual(bool(nu_rc), bool(bash_rc),
                                 f"{name} exited differently (bash {bash_rc}, nu {nu_rc})")
                self.assertEqual(nu_files, bash_files,
                                 f"{name} left different files\n{delivered.content}")

    def test_glob_loops_match_bash_and_survive_a_project_edit_round_trip(self):
        patterns = ("*.txt", "logs/*.log", "a?.txt", "a[0-9].txt",
                    "missing*.txt", "**/*.txt", "*/file.txt",
                    "a/**/file.txt", ".*", "a/.*", "[.]hidden*")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prepare(root)
            for name in ("a1.txt", "a2.txt", "space name.txt", ".hidden.txt",
                         "logs/a.log", "logs/b.log", "a/file.txt",
                         "a/deep/file.txt", "a/deep/nested.txt",
                         "a/.hidden.txt", ".hidden/file.txt"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture\n", encoding="utf-8")

            for pattern in patterns:
                with self.subTest(pattern=pattern):
                    script = f'for f in {pattern}; do echo "$f"; done'
                    delivered = self.pair.deliver(script + "\n")
                    self.assertTrue(delivered.success, delivered.errors)
                    reopened = self.pair.project(delivered.content)
                    self.assertTrue(reopened.success, reopened.errors)
                    bash_file = root / "task.sh"
                    nu_file = root / "task.nu"
                    round_trip_file = root / "round-trip.sh"
                    bash_file.write_text(script + "\n", encoding="utf-8", newline="\n")
                    nu_file.write_text(delivered.content, encoding="utf-8", newline="\n")
                    round_trip_file.write_text(reopened.content, encoding="utf-8", newline="\n")
                    expected = run([self.bash, bash_file.name], root)
                    actual = run([self.nu, nu_file.name], root)
                    round_trip = run([self.bash, round_trip_file.name], root)
                    self.assertEqual(actual, expected, delivered.content)
                    self.assertEqual(round_trip, expected, reopened.content)

    def test_glob_paths_with_dot_segments_are_refused(self):
        for pattern in ("logs/../*.txt", "./logs/../*.txt", "logs/./*.txt"):
            with self.subTest(pattern=pattern):
                result = self.pair.deliver(
                    f'for f in {pattern}; do echo "$f"; done\n')
                self.assertFalse(result.success)
                self.assertIn("dot path component", " ".join(result.errors))

    def test_single_quoted_dollar_patterns_remain_literal(self):
        script = "grep '$needle' data/access.log"
        delivered = self.pair.deliver(script + "\n")
        self.assertTrue(delivered.success, delivered.errors)
        (bash_rc, bash_out, bash_err, bash_files,
         nu_rc, nu_out, nu_err, nu_files) = self.execute(
            script, delivered.content)
        self.assertEqual(nu_out, bash_out)
        self.assertEqual(nu_err, bash_err)
        self.assertEqual(bool(nu_rc), bool(bash_rc))
        self.assertEqual(nu_files, bash_files)

    def test_dynamic_grep_sed_patterns_and_head_counts_are_refused(self):
        for script in (
            'needle=ERROR\ngrep "$needle" "data/app log.txt"',
            'needle=GET\nsed "s/$needle/POST/g" data/access.log',
            'count=2\nhead -n "$count" data/names.txt',
        ):
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertFalse(result.success)
                self.assertIn("shell variable expansion", " ".join(result.errors))

    def test_fixed_grep_rejects_conflicting_regex_modes_and_newline_patterns(self):
        scripts = [
            "grep -F -E alpha data/literal-patterns.txt",
            "grep -F -G alpha data/literal-patterns.txt",
            "grep -F 'first" + "\n" + "second' data/literal-patterns.txt",
        ]
        for script in scripts:
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertFalse(result.success)
                self.assertTrue(" ".join(result.errors).strip())

    def test_only_bounded_simple_brace_expansions_are_expanded(self):
        result = self.pair.deliver(
            'for name in {red,green,blue}; do echo "$name"; done\n')
        self.assertTrue(result.success, result.errors)
        self.assertIn('["red" "green" "blue"]', result.content)
        numeric = self.pair.deliver('for n in {2..5}; do echo "$n"; done\n')
        self.assertTrue(numeric.success, numeric.errors)
        self.assertIn('["2" "3" "4" "5"]', numeric.content)
        for word in ("{1..300}", "{01..03}", "{-1..2}", "{1..3..0}",
                     "{a,,b}", "{{a,b},c}"):
            with self.subTest(word=word):
                refused = self.pair.deliver(
                    f'for name in {word}; do echo "$name"; done\n')
                self.assertFalse(refused.success)
                self.assertTrue(" ".join(refused.errors).strip())

    def test_new_grep_and_brace_forms_survive_reverse_projection(self):
        scripts = (
            'for name in {alpha,beta,gamma}; do echo "$name"; done',
            'for n in {5..1..2}; do echo "$n"; done',
        )
        for script in scripts:
            with self.subTest(script=script):
                delivered = self.pair.deliver(script + "\n")
                self.assertTrue(delivered.success, delivered.errors)
                reopened = self.pair.project(delivered.content)
                self.assertTrue(reopened.success, reopened.errors)
                bash_root = Path(tempfile.mkdtemp())
                nu_root = Path(tempfile.mkdtemp())
                self.addCleanup(shutil.rmtree, bash_root, True)
                self.addCleanup(shutil.rmtree, nu_root, True)
                prepare(bash_root)
                prepare(nu_root)
                (bash_root / "script.sh").write_text(
                    script + "\n", encoding="utf-8", newline="\n")
                (nu_root / "script.nu").write_text(
                    delivered.content, encoding="utf-8", newline="\n")
                (bash_root / "reopened.sh").write_text(
                    reopened.content, encoding="utf-8", newline="\n")
                expected = run([self.bash, "script.sh"], bash_root)
                actual = run([self.nu, "script.nu"], nu_root)
                round_trip = run([self.bash, "reopened.sh"], bash_root)
                self.assertEqual(actual, expected, delivered.content)
                self.assertEqual(round_trip, expected, reopened.content)

    def _fixed_ignore_case_run(self, script: str):
        """Deliver, reverse-project and execute one `-F -i` script.

        Returns the delivered content and the three interpreter runs so the
        caller can compare the Nushell output with the expected lines
        independently of whether this host has a working `grep`.
        """
        delivered = self.pair.deliver(script + "\n")
        self.assertTrue(delivered.success, delivered.errors)
        reopened = self.pair.project(delivered.content)
        self.assertTrue(reopened.success, reopened.errors)
        bash_root = Path(tempfile.mkdtemp())
        nu_root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bash_root, True)
        self.addCleanup(shutil.rmtree, nu_root, True)
        prepare(bash_root)
        prepare(nu_root)
        (bash_root / "script.sh").write_text(
            script + "\n", encoding="utf-8", newline="\n")
        (nu_root / "script.nu").write_text(
            delivered.content, encoding="utf-8", newline="\n")
        (bash_root / "reopened.sh").write_text(
            reopened.content, encoding="utf-8", newline="\n")
        actual = run([self.nu, "script.nu"], nu_root)
        return delivered, bash_root, actual

    def test_fixed_ignore_case_translation_matches_expected_lines(self):
        """The Nushell side must print exactly what `grep -F -i` prints.

        This comparison does not depend on the host `grep` at all: the expected
        lines are the ones a correct `-F -i` produces for the fixture.
        """
        for script, expected_line in FIXED_IGNORE_CASE_EXPECTED.items():
            with self.subTest(script=script):
                delivered, _root, actual = self._fixed_ignore_case_run(script)
                nu_rc, nu_out, nu_err = actual
                self.assertEqual(nu_out, expected_line,
                                 f"{script} printed the wrong lines\n"
                                 f"{delivered.content}")
                self.assertEqual(bool(nu_rc), False,
                                 f"{script} failed in nu: {nu_err!r}\n"
                                 f"{delivered.content}")

    def test_fixed_ignore_case_matches_a_working_host_grep(self):
        """Byte-for-byte bash comparison for `-F -i`, when this host can run it.

        Git for Windows ships a GNU grep 3.0 that aborts (SIGABRT) whenever
        `-F` and `-i` appear together, so the reference run is delegated to a
        grep on the same machine that survives the combination. When the host
        has no such grep, only this host-side comparison is skipped -- the
        translated Nushell run is still verified by
        `test_fixed_ignore_case_translation_matches_expected_lines`.
        """
        reference = find_reference_grep(self.bash)
        if reference is None:
            self.skipTest(
                "no host grep can run -F -i (Git for Windows GNU grep 3.0 "
                "aborts on that combination): bash reference comparison "
                "skipped, Nushell translation is still checked by "
                "test_fixed_ignore_case_translation_matches_expected_lines")
        for script, expected_line in FIXED_IGNORE_CASE_EXPECTED.items():
            with self.subTest(script=script):
                delivered, bash_root, actual = self._fixed_ignore_case_run(script)
                expected = self.run_bash("script.sh", bash_root, reference)
                round_trip = self.run_bash("reopened.sh", bash_root, reference)
                self.assertEqual(expected[0], 0,
                                 f"{reference} failed on {script}: "
                                 f"{expected[2]!r}")
                self.assertEqual(expected[1], expected_line,
                                 f"{reference} printed unexpected lines for "
                                 f"{script}")
                self.assertEqual(actual, expected, delivered.content)
                self.assertEqual(round_trip, expected, delivered.content)

    def test_dynamic_or_reassigned_file_paths_are_refused(self):
        for script in (
            'directory="$ROOT/out"\nmkdir -p "$directory"',
            'directory="data"\ncat "$directory/names.txt"',
            'target_file="out/a.txt"\ntarget_file="out/b.txt"\n'
            'cp data/names.txt "$target_file"',
        ):
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertFalse(result.success)
                self.assertIn("dynamic shell path", " ".join(result.errors))

    def test_multiple_file_inputs_are_refused_with_a_clear_reason(self):
        for script in (
            "grep GET data/access.log data/other.log",
            "wc -l data/access.log data/other.log",
            "sort data/names.txt data/other.txt",
            "head -n 1 data/access.log data/other.log",
            "cut -d, -f2 data/scores.csv data/other.csv",
            "uniq data/names.txt data/other.txt",
        ):
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertFalse(result.success)
                self.assertIn("multiple input files", " ".join(result.errors))

    def test_recursive_rm_refuses_root_and_wildcard_targets(self):
        for script in ("rm -r /", "rm -rf .", "rm -rf *"):
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertFalse(result.success)
                self.assertTrue(" ".join(result.errors).strip())

    def test_quoted_file_globs_remain_literal_paths(self):
        for script in ("touch 'data/literal*.tmp'",
                       r"touch data/literal\*.tmp"):
            with self.subTest(script=script):
                result = self.pair.deliver(script + "\n")
                self.assertTrue(result.success, result.errors)

    def test_parallel_projections_do_not_share_parser_state(self):
        def project(index):
            path = f"data/concurrent_{index:03d}.txt"
            source = f'input_file="{path}"\ncat "$input_file"\n'
            result = self.pair.deliver(source)
            if not result.success:
                return index, "refused", " ".join(result.errors)
            expected = f'open --raw "{path}"'
            if expected not in result.content:
                return index, "wrong path", result.content
            projected = self.pair.project(result.content)
            if not projected.success:
                return index, "reverse refused", " ".join(projected.errors)
            if path not in projected.content:
                return index, "reverse wrong path", projected.content
            return None

        with ThreadPoolExecutor(max_workers=12) as pool:
            failures = [result for result in pool.map(project, range(128))
                        if result is not None]
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
