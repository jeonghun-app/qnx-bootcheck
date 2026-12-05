import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bootcheck import analyze


class BootcheckTests(unittest.TestCase):
    def codes(self, source):
        return [(f.line, f.code, f.severity) for f in analyze(source)]

    def test_good_fixture(self):
        source = (ROOT / "tests/fixtures/good.build").read_text()
        self.assertEqual([], self.codes(source))

    def test_bad_fixture(self):
        source = (ROOT / "tests/fixtures/bad.build").read_text()
        self.assertEqual([(7, "MISSING_IMAGE_EXECUTABLE", "error"),
                          (8, "BROKEN_IMAGE_LINK", "error"),
                          (9, "PATH_MISMATCH", "warning")], self.codes(source))

    def test_external_path_is_not_definite_missing(self):
        self.assertEqual([(2, "UNVERIFIED_EXTERNAL_PATH", "info")], self.codes("[+script] .s = {\n /usr/bin/later &\n}\n"))

    def test_unknown_path_is_not_definite_missing(self):
        self.assertEqual([(2, "UNKNOWN_PATH", "info")], self.codes("[+script] .s = {\n later &\n}\n"))

    def test_relative_and_chained_links(self):
        source = "[+script] .s = {\n /bin/sh &\n}\n[type=link] /bin/sh=../sbin/shell\n[type=link] /sbin/shell=/proc/boot/ksh\nksh\n"
        self.assertEqual([], self.codes(source))

    def test_declared_directory_makes_child_indeterminate(self):
        source = "[+script] .s = {\n /proc/boot/app &\n}\n[type=dir] /proc/boot=hostdir\n"
        self.assertEqual([(2, "UNVERIFIED_IMAGE_PATH", "info")], self.codes(source))

    def test_command_local_path_does_not_leak(self):
        source = "[+script] .s = {\n PATH=/proc/boot app &\n app &\n}\napp\n"
        self.assertEqual([(3, "UNKNOWN_PATH", "info")], self.codes(source))

    def test_literal_internal_commands_and_destination_mapping(self):
        source = "[+script] .s = {\n display_msg Hello\n reopen /dev/con1\n waitfor /dev/con1\n /bin/app &\n}\n/bin/app=host-app\n"
        self.assertEqual([], self.codes(source))

    def test_link_cycle(self):
        source = "[type=link] /proc/boot/a=b\n[type=link] /proc/boot/b=a\n"
        self.assertEqual(["LINK_CYCLE", "LINK_CYCLE"], [x[1] for x in self.codes(source)])

    def test_custom_layout_suppresses_missing(self):
        source = "[prefix=bin]\n[+script] .s = {\n /proc/boot/foo\n}\n"
        self.assertNotIn("MISSING_IMAGE_EXECUTABLE", [x[1] for x in self.codes(source)])

    def test_runtime_link_uses_script_order(self):
        source = """[+script] .s = {
 /bin/app
 procmgr_symlink /proc/boot /bin
 /bin/app
}
app
"""
        self.assertEqual([(2, "UNVERIFIED_EXTERNAL_PATH", "info")], self.codes(source))

    def test_static_link_is_available_before_script_command(self):
        source = """[+script] .s = {
 /bin/app
}
[type=link] /bin=/proc/boot
app
"""
        self.assertEqual([], self.codes(source))

    def test_external_modifier_requires_a_target_executable(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=/proc/boot
}
[+script] .s = {
 [+external] waitfor /dev/con1
}
"""
        self.assertEqual([(5, "UNVERIFIED_COMMAND", "info")], self.codes(source))

    def test_only_bootstrap_inline_sets_path(self):
        source = """/etc/config = {
 PATH=/proc/boot
}
[+script] .s = {
 app
}
app
"""
        self.assertEqual([(5, "UNKNOWN_PATH", "info")], self.codes(source))

    def test_dynamic_bootstrap_path_invalidates_earlier_literal(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=/proc/boot
 PATH=$BOOT_PATH
}
[+script] .s = {
 app
}
app
"""
        self.assertEqual([(6, "UNKNOWN_PATH", "info")], self.codes(source))

    def test_empty_bootstrap_path_does_not_crash(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=
}
[+script] .s = {
 app
}
app
"""
        self.assertEqual([(5, "UNVERIFIED_COMMAND", "info")], self.codes(source))

    def test_dynamic_destination_suppresses_definite_absence(self):
        source = """[+script] .s = {
 /proc/boot/app
}
$DEST=host-app
"""
        self.assertNotIn("MISSING_IMAGE_EXECUTABLE", [x[1] for x in self.codes(source)])

    def test_persistent_optional_and_include_are_not_files(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=/proc/boot
}
[+script] .s = {
 app
}
[+optional]
app
[-optional]
[+include] other.build
"""
        self.assertNotIn("PATH_MISMATCH", [x[1] for x in self.codes(source)])
        self.assertNotEqual([], self.codes(source))

    def test_included_buildfile_can_supply_missing_image_command(self):
        source = """[+script] .s = {
 /proc/boot/app
}
[+include] extra.build
"""
        self.assertNotIn("MISSING_IMAGE_EXECUTABLE", [x[1] for x in self.codes(source)])

    def test_optional_entry_does_not_prove_command_exists(self):
        source = """[+script] .s = {
 /proc/boot/app
}
[+optional]
app=host-app
"""
        self.assertEqual([(2, "UNVERIFIED_IMAGE_PATH", "info")], self.codes(source))

    def test_directory_alias_and_relative_path_are_indeterminate(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=/bin:relative
}
[+script] .s = {
 app
}
[type=link] /bin=/proc/boot
/elsewhere/app=host-app
"""
        self.assertNotIn("PATH_MISMATCH", [x[1] for x in self.codes(source)])

    def test_external_directory_alias_does_not_prove_path_mismatch(self):
        source = """[virtual=x86_64,bios] .boot = {
 PATH=/bin
}
[+script] .s = {
 app
}
[type=link] /bin=/mounted/bin
/proc/boot/app=host-app
"""
        self.assertEqual([(5, "UNVERIFIED_COMMAND", "info")], self.codes(source))

    def test_long_acyclic_link_chain_is_not_a_cycle(self):
        links = "".join("[type=link] /proc/boot/a%d=a%d\n" % (i, i + 1) for i in range(25))
        self.assertEqual([], self.codes(links + "a25\n"))

    def test_invalid_utf8_is_a_cli_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.build"
            path.write_bytes(b"\xff")
            result = subprocess.run([sys.executable, str(ROOT / "bootcheck.py"), str(path)],
                                    text=True, capture_output=True)
        self.assertEqual(2, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_cli_json_and_exit_status(self):
        bad = ROOT / "tests/fixtures/bad.build"
        result = subprocess.run([sys.executable, str(ROOT / "bootcheck.py"), "--format", "json", str(bad)], text=True, capture_output=True)
        self.assertEqual(1, result.returncode)
        data = json.loads(result.stdout)
        self.assertEqual(1, data["schema_version"])
        self.assertEqual(sorted(data["findings"], key=lambda x: (x["line"], x["code"], x["message"])), data["findings"])


if __name__ == "__main__":
    unittest.main()
