import base64
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/online-compiler/scripts"))
from firmware import local_inputs, validate_version


INI = "[env:uno]\nplatform = atmelavr\nboard = uno\nframework = arduino\n"


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
        return path

    def test_arduino(self):
        self.put("platformio.ini", INI)
        source = self.put("src/main.cpp", "// 灯\r\nvoid setup() {}\r\nvoid loop() {}\r\n")
        self.put("lib/README", "")
        self.put(".pio/build/uno/program.bin", "unused")
        fields = local_inputs("arduino", self.root)
        self.assertEqual(set(fields), {"encoded_ini", "encoded_sketch"})
        self.assertEqual(base64.b64decode(fields["encoded_ini"]), INI.encode())
        self.assertEqual(base64.b64decode(fields["encoded_sketch"]), source.read_bytes())

    def test_ini_restrictions(self):
        self.put("src/main.cpp", "void setup() {}")
        for ini in ("[env:uno]", "platform=atmelavr", INI.replace("arduino", "espidf"),
                    INI + "extra_scripts=run.py", INI + "platform_packages=package",
                    INI + "lib_deps=https://example.org/lib"):
            self.put("platformio.ini", ini)
            with self.subTest(ini=ini), self.assertRaises(ValueError):
                local_inputs("arduino", self.root)

    def test_idf_template(self):
        main = self.put("main/main.cpp", 'extern "C" void app_main(void) {}')
        defaults = self.put("sdkconfig.defaults", "CONFIG_LOG_DEFAULT_LEVEL=2\n")
        manifest = self.put("main/idf_component.yml", "dependencies:\n  espressif/led_strip: ^3\n")
        self.put("CMakeLists.txt", "cmake_minimum_required(VERSION 3.16)\n"
                 "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(blink)\n")
        self.put("main/CMakeLists.txt", 'idf_component_register(SRCS "main.cpp"\n INCLUDE_DIRS ".")')
        fields = local_inputs("idf", self.root)
        self.assertEqual(fields.pop("main_file"), "main.cpp")
        self.assertEqual({key: base64.b64decode(value) for key, value in fields.items()},
                         {"encoded_main": main.read_bytes(), "encoded_sdkconfig": defaults.read_bytes(),
                          "encoded_manifest": manifest.read_bytes()})

    def test_manifest_restrictions(self):
        self.put("main/main.c", "void app_main(void) {}")
        for key in ("git", "path", "override_path", "registry_url", "service_url"):
            self.put("main/idf_component.yml", f"dependencies:\n  lib:\n    {key}: bad")
            with self.subTest(key=key), self.assertRaises(ValueError):
                local_inputs("idf", self.root)

    def test_extra_files_are_not_dropped(self):
        self.put("main/main.c", "void app_main(void) {}")
        self.assertEqual(local_inputs("idf", self.root)["main_file"], "main.c")
        for name in ("sdkconfig", "partitions.csv", "components/display/display.c",
                     "main/main.cpp", "main/config.h", "main/CMakeLists.txt", "CMakeLists.txt"):
            extra = self.put(name, "custom")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "project_url"):
                local_inputs("idf", self.root)
            extra.unlink()

    def test_no_linked_input(self):
        source = self.put("build/other/main.c", "private")
        try:
            (self.root / "main").symlink_to(source.parent, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "符号链接"):
            local_inputs("idf", self.root)

    def test_versions(self):
        validate_version("arduino", "6.1.18")
        for tag in ("v6.0.2", "v5.4", "v6.0-rc1", "latest", "release-v5.5"):
            validate_version("idf", tag)
        for kind, version in (("arduino", "6.1.18+extra"), ("idf", "5.4"), ("idf", "v5.4/other")):
            with self.subTest(version=version), self.assertRaises(ValueError):
                validate_version(kind, version)
