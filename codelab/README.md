# Trace a missing executable in a QNX 8 image buildfile

**Outcome:** locate a stale startup path, correct it, and see the host check change from exit 1 to exit 0. You need Python 3.9 or later and the QNX Bootcheck source. No target or SDK is needed for this exercise.

## 1. Look at the two namespaces

A buildfile describes what will exist in the image. A startup script runs in that target namespace. The right-hand side of `/proc/boot/telemetry=telemetry` names a host-side input for `mkifs`; the left-hand side names its location in the image. An old name can survive in the startup script after the image entry is renamed.

Open `codelab/before.build`. Its `[+script]` block starts `/proc/boot/telemetry-old &`, while the file mapping declares `/proc/boot/telemetry`. The names in this training image are fictional; these files are inputs to the analyzer, not a bootable BSP.

## 2. Reproduce the finding

After downloading the source ZIP, extract it to a new directory and enter it:

```sh
unzip source.zip -d qnx-bootcheck
cd qnx-bootcheck
python3 bootcheck.py codelab/before.build
echo $?
```

The diagnostic names line 8 and `MISSING_IMAGE_EXECUTABLE`. The return code is **1**. Return code 1 here refers to an analyzer finding, not to a target crash.

## 3. Change only the target path

Change `/proc/boot/telemetry-old` to `/proc/boot/telemetry` in the startup line. Keep the background marker and file mapping. You can compare the supplied versions and test the corrected one:

```sh
diff -u codelab/before.build codelab/after.build
python3 bootcheck.py codelab/after.build
echo $?
```

The checker reports **no findings within supported syntax** and exits 0. The edit makes the referenced name and declared destination agree. `diff` itself returns 1 when the files differ.

## 4. Inspect the evidence in CI

```sh
python3 bootcheck.py --format json codelab/before.build
python3 -m unittest discover -s tests -v
```

In the JSON, inspect the source `line`, diagnostic `code` and `severity`; do not parse the English message. A definite error sets exit 1. Informational findings identify cases that cannot be resolved from the declared image. Review warnings and information even when the command returns 0.

## Where this check stops

An image path check does not prove that the host binary exists, has the right architecture, can find its libraries or successfully boots. Dynamic paths and later-mounted filesystems may need manual inspection. Before releasing a real image, use the appropriate QNX toolchain to build and inspect it, then exercise the startup on your target.

Official references: [QNX OS 8 script files](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/nto_script.html) and [mkifs file specifications](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html).
