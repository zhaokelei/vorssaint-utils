#!/usr/bin/env python3
"""Add Intel Mac CPU/GPU temperature support to a Vorssaint checkout.

The upstream temperature selector only knows Apple Silicon sensor layouts, so
on an Intel Mac the CPU reading stays empty. This script teaches it the Intel
SMC keys documented by the community workaround:

  * TC1C-TC4C  the four CPU cores (i5-8250U is a 4-core part)
  * TCGC       the Intel GPU temperature
  * TC...      the remaining auxiliary CPU thermal readings

Every replacement is guarded: if the expected upstream text is gone the script
stops instead of producing a silently half-patched build. Re-running it on an
already patched tree is a no-op, so the scheduled build can call it every time.
"""

import argparse
import pathlib
import sys

MARKER = "intel-tempfix-v1"

SELECTOR = "Sources/Vorssaint/Services/Metrics/TemperatureSensorSelector.swift"
SELF_TEST = "Sources/Vorssaint/Support/SelfTest.swift"
MONITOR = "Sources/Vorssaint/Services/SystemMonitor/SystemMonitor.swift"
FAN = "Sources/Vorssaint/Services/FanControl/FanControlHardware.swift"

# (file, upstream text, replacement, short label for the log)
EDITS = [
    (
        SELECTOR,
        """    case unmappedAppleSilicon
    case generic
}""",
        """    case intel
    case unmappedAppleSilicon
    case generic
}""",
        "platform case",
    ),
    (
        SELECTOR,
        """    static func platform(brandString: String?) -> CPUTemperaturePlatform {
        let brand = brandString?.trimmingCharacters(in: .whitespacesAndNewlines) ?? \x22\x22""",
        """    // Intel Macs expose their per-core readings as TC1C-TC4C. The auxiliary
    // TC0E, TC0F, TC0P, TCMX, TCSA and TCXC keys are CPU thermal readings but
    // not individual cores, and TCGC is the GPU.
    private static let intelCPUCoreKeys: Set<String> = [
        "TC1C", "TC2C", "TC3C", "TC4C",
    ]

    /// The Intel GPU temperature key. It shares the TC prefix with the CPU
    /// cores, so the CPU family has to exclude it by name.
    static let intelGPUTemperatureKey = "TCGC"

    static func platform(brandString: String?) -> CPUTemperaturePlatform {
        let brand = brandString?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if brand.range(of: "Intel", options: .caseInsensitive) != nil { return .intel }""",
        "intel core keys and brand detection",
    ),
    (
        SELECTOR,
        """        case .appleM1Family, .appleM2Family, .appleM3Family, .appleM4Family,
             .appleM4ProFamily, .appleM4MaxFamily, .appleM5Family:
            return true
        case .unmappedAppleSilicon, .generic: return false""",
        """        case .appleM1Family, .appleM2Family, .appleM3Family, .appleM4Family,
             .appleM4ProFamily, .appleM4MaxFamily, .appleM5Family, .intel:
            return true
        case .unmappedAppleSilicon, .generic: return false""",
        "hasCPUCoreSet",
    ),
    (
        SELECTOR,
        """        case .appleM5Family:
            return appleM5CPUCoreKeys.contains(key)
        case .unmappedAppleSilicon, .generic:
            return false""",
        """        case .appleM5Family:
            return appleM5CPUCoreKeys.contains(key)
        case .intel:
            return intelCPUCoreKeys.contains(key)
        case .unmappedAppleSilicon, .generic:
            return false""",
        "isCPUCoreKey",
    ),
    (
        SELECTOR,
        """        if key.hasPrefix("Tp") || key.hasPrefix("Te") { return true }
        return platform == .appleM3Family && key.hasPrefix("Tf")""",
        """        if key.hasPrefix("Tp") || key.hasPrefix("Te") { return true }
        if platform == .intel {
            return key.hasPrefix("TC") && key != intelGPUTemperatureKey
        }
        return platform == .appleM3Family && key.hasPrefix("Tf")""",
        "isCPUTemperatureKey",
    ),
    (
        SELF_TEST,
        """            let keys = smc.keys { $0.hasPrefix("Tp") || $0.hasPrefix("Te") || $0.hasPrefix("Tg") }""",
        """            let keys = smc.keys {
                $0.hasPrefix("Tp") || $0.hasPrefix("Te") || $0.hasPrefix("Tg")
                    || $0.hasPrefix("TC")
            }""",
        "self-test temperature probe",
    ),
    (
        SELF_TEST,
        """            name.hasPrefix("Tp") || name.hasPrefix("Te") || name.hasPrefix("Tg")
                || name.range(of: "^TB[0-9]T$", options: .regularExpression) != nil""",
        """            name.hasPrefix("Tp") || name.hasPrefix("Te") || name.hasPrefix("Tg")
                || name.hasPrefix("TC")
                || name.range(of: "^TB[0-9]T$", options: .regularExpression) != nil""",
        "sensor dump filter",
    ),
    (
        SELF_TEST,
        """            } else if key.name.hasPrefix("Tg") {
                component = "gpu\x22""",
        """            } else if key.name.hasPrefix("Tg")
                        || key.name == TemperatureSensorSelector.intelGPUTemperatureKey {
                component = "gpu\x22""",
        "sensor dump GPU classification",
    ),
    (
        MONITOR,
        """            TemperatureSensorSelector.isCPUTemperatureKey(name, platform: cpuTemperaturePlatform)
                || name.hasPrefix("Tg")
                || name.range(of: "^TB[0-9]T$", options: .regularExpression) != nil""",
        """            TemperatureSensorSelector.isCPUTemperatureKey(name, platform: cpuTemperaturePlatform)
                || name.hasPrefix("Tg")
                || name == TemperatureSensorSelector.intelGPUTemperatureKey
                || name.range(of: "^TB[0-9]T$", options: .regularExpression) != nil""",
        "monitor key discovery",
    ),
    (
        MONITOR,
        """        gpuKeys = all.filter { $0.name.hasPrefix("Tg") }""",
        """        gpuKeys = all.filter {
            $0.name.hasPrefix("Tg")
                || $0.name == TemperatureSensorSelector.intelGPUTemperatureKey
        }""",
        "monitor GPU keys",
    ),
    (
        FAN,
        """        let keys = client.keys { name in
            TemperatureSensorSelector.isCPUTemperatureKey(name, platform: temperaturePlatform)
                || name.hasPrefix("Tg")
        }""",
        """        let keys = client.keys { name in
            TemperatureSensorSelector.isCPUTemperatureKey(name, platform: temperaturePlatform)
                || name.hasPrefix("Tg")
                || name == TemperatureSensorSelector.intelGPUTemperatureKey
        }""",
        "fan control key discovery",
    ),
    (
        FAN,
        """            gpu: keys.filter { $0.name.hasPrefix("Tg") }""",
        """            gpu: keys.filter {
                $0.name.hasPrefix("Tg")
                    || $0.name == TemperatureSensorSelector.intelGPUTemperatureKey
            }""",
        "fan control GPU keys",
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".", help="checkout root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    texts = {}
    for path, _, _, _ in EDITS:
        if path not in texts:
            file = root / path
            if not file.is_file():
                print(f"::error file={path}::missing source file {path}", file=sys.stderr)
                return 1
            texts[path] = file.read_text(encoding="utf-8")

    applied, skipped, failures = [], [], []
    for path, old, new, label in EDITS:
        body = texts[path]
        if new in body:
            skipped.append(label)
            continue
        if old not in body:
            failures.append(f"{path}: {label} (expected text not found)")
            continue
        texts[path] = body.replace(old, new, 1)
        applied.append(label)

    for line in failures:
        print(f"::error::{line}", file=sys.stderr)
    if failures:
        print("the upstream sources moved; update apply-intel-temperature-fix.py", file=sys.stderr)
        return 1

    for path, body in texts.items():
        (root / path).write_text(body, encoding="utf-8", newline="\n")

    print(f"{MARKER}: applied {len(applied)}, already present {len(skipped)}")
    for label in applied:
        print(f"  + {label}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
