#!/usr/bin/env python3
"""
============================================================
 AWUS036ACH (RTL8812AU) Driver Installer for Raspberry Pi
 Tested on: Kali Linux ARM64 / RPi 4B
 Chipset: Realtek RTL8812AU
============================================================
"""

import os
import sys
import subprocess
import shutil
import time
import traceback

# ── ANSI Colors ───────────────────────────────────────────
RED    = "\033[0;31m"
GREEN  = "\033[0;32m"
YELLOW = "\033[1;33m"
CYAN   = "\033[0;36m"
BOLD   = "\033[1m"
NC     = "\033[0m"

DRIVER_REPO = "https://github.com/aircrack-ng/rtl8812au.git"
DRIVER_DIR  = "/usr/local/src/rtl8812au"

# Known USB IDs for AWUS036ACH variants
AWUS036ACH_USB_IDS = ("0bda:8812", "0bda:881a", "0bda:a811")

WIRELESS_TOOLS = [
    "aircrack-ng",
    "iw",
    "wireless-tools",
    "net-tools",
    "rfkill",
]

# ── Logging helpers ───────────────────────────────────────
def info(msg):    print(f"{CYAN}[*]{NC} {msg}")
def success(msg): print(f"{GREEN}[+]{NC} {msg}")
def warn(msg):    print(f"{YELLOW}[!]{NC} {msg}")
def step(n, msg): print(f"\n{BOLD}{CYAN}[Step {n}]{NC} {BOLD}{msg}{NC}")

def error(msg, fatal=True):
    print(f"\n{RED}{'═'*50}{NC}")
    print(f"{RED}[ERROR]{NC} {msg}")
    print(f"{RED}{'═'*50}{NC}")
    if fatal:
        print(f"\n{YELLOW}Tip:{NC} Check the error above and re-run the installer.")
        print(f"     If the issue persists, try: {CYAN}sudo apt-get update && sudo apt-get upgrade{NC}\n")
        sys.exit(1)


# ── Command runner ────────────────────────────────────────
def run(cmd, check=True, capture=False, timeout=300):
    """Run a shell command. Always returns CompletedProcess or exits."""
    try:
        result = subprocess.run(
            cmd,
            shell=isinstance(cmd, str),
            text=True,
            capture_output=capture,
            timeout=timeout,
        )
        if check and result.returncode != 0:
            err_detail = result.stderr.strip() if capture and result.stderr else "(no stderr captured)"
            error(f"Command failed (exit {result.returncode}): {cmd}\n  Detail: {err_detail}")
        return result
    except subprocess.TimeoutExpired:
        error(f"Command timed out after {timeout}s: {cmd}")
    except FileNotFoundError as e:
        error(f"Command not found: {e}")
    except Exception as e:
        error(f"Unexpected error running command '{cmd}': {e}")
    sys.exit(1)  # Never returns None


# ── Pre-flight checks ─────────────────────────────────────

def check_root():
    if os.geteuid() != 0:
        error(f"Please run as root:\n  sudo python3 {sys.argv[0]}", fatal=True)


def check_internet():
    info("Checking internet connectivity...")
    result = run("ping -c 1 -W 5 8.8.8.8", check=False, capture=True)
    if result.returncode != 0:
        error("No internet connection detected. Please connect and retry.")
    success("Internet connectivity confirmed.")


def check_disk_space(min_mb=500):
    info("Checking available disk space...")
    stat = shutil.disk_usage("/")
    free_mb = stat.free // (1024 * 1024)
    if free_mb < min_mb:
        error(f"Not enough disk space. Need {min_mb}MB free, only {free_mb}MB available.")
    success(f"Disk space OK ({free_mb}MB free).")


def check_usb_adapter():
    info("Checking for RTL8812AU USB adapter...")
    result = run("lsusb", check=False, capture=True)
    if any(uid in result.stdout for uid in AWUS036ACH_USB_IDS):
        success("AWUS036ACH adapter detected via USB.")
    else:
        warn("AWUS036ACH not detected via lsusb. Make sure it's plugged in.")
        warn("Continuing anyway — driver will still be installed.")


def check_rpi5():
    """Warn and optionally abort on RPi 5 where the driver has known issues."""
    info("Checking hardware model...")
    try:
        with open("/proc/device-tree/model", "r") as f:
            model = f.read().strip().rstrip("\x00")
        info(f"Detected: {model}")
        if "Raspberry Pi 5" in model:
            print(f"\n{YELLOW}{'═'*50}{NC}")
            warn("Raspberry Pi 5 detected!")
            warn("The RTL8812AU driver has known kernel compatibility")
            warn("issues on RPi 5. Monitor mode may NOT work.")
            print(f"{YELLOW}{'═'*50}{NC}\n")
            try:
                ans = input(f"{BOLD}  Continue anyway? [y/N]: {NC}").strip().lower()
            except (KeyboardInterrupt, EOFError):
                print()
                sys.exit(0)
            if ans not in ("y", "yes"):
                print(f"\n{YELLOW}Aborted.{NC}\n")
                sys.exit(0)
            print()
    except FileNotFoundError:
        warn("Could not read /proc/device-tree/model — skipping hardware check.")


def check_kernel_stale():
    """
    Detect kernel/headers mismatch — the #1 cause of DKMS build failure.

    This happens when the kernel was updated via apt but the system hasn't
    been rebooted. uname -r reports the OLD running kernel, but apt just
    installed headers for the NEW one, so they don't match and DKMS fails.

    We check:
      1. Whether /lib/modules/<uname -r>/build symlink exists (headers present)
      2. Whether the running kernel matches the latest installed kernel package
    """
    info("Checking for kernel/headers mismatch...")
    kernel = os.uname().release
    build_path = f"/lib/modules/{kernel}/build"

    # Check 1: does the build symlink/dir exist for the running kernel?
    if not os.path.exists(build_path):
        print(f"\n{RED}{'═'*50}{NC}")
        warn(f"No kernel headers found for running kernel: {kernel}")
        warn(f"Expected at: {build_path}")
        warn("This usually means the kernel was recently updated but")
        warn("the system hasn't been rebooted yet.")
        print(f"{RED}{'═'*50}{NC}")
        print(f"\n{BOLD}Please reboot and re-run this installer:{NC}")
        print(f"  sudo reboot\n")
        sys.exit(1)

    # Check 2: compare running kernel to latest installed kernel package version
    result = run(
        "dpkg -l | grep -E '^ii.*linux-image|^ii.*raspberrypi-kernel' | awk '{print $3}' | head -1",
        check=False, capture=True
    )
    pkg_version = result.stdout.strip()
    if pkg_version and kernel not in pkg_version and pkg_version not in kernel:
        warn(f"Running kernel ({kernel}) may not match installed package ({pkg_version}).")
        warn("Consider rebooting if the DKMS build fails.")
    else:
        success(f"Kernel headers check passed for: {kernel}")


def get_build_deps():
    """Resolved at call-time (inside main), safely after check_root()."""
    kernel = os.uname().release
    arch   = os.uname().machine

    deps = [
        "git",
        "build-essential",
        "dkms",
        "bc",
        "mokutil",
        "libelf-dev",       # needed for newer kernels
    ]

    # Try the versioned header package first (most reliable)
    deps.append(f"linux-headers-{kernel}")

    # Also always install the RPi-specific headers meta-package as a fallback.
    # On Raspberry Pi OS, raspberrypi-kernel-headers installs headers that match
    # the apt-installed kernel, which may differ from a rpi-update kernel.
    deps.append("raspberrypi-kernel-headers")

    return deps


# ── Banner & single confirmation ──────────────────────────

def print_banner():
    kernel = os.uname().release
    arch   = os.uname().machine
    print(f"{CYAN}")
    print("  ╔═══════════════════════════════════════════════╗")
    print("  ║     AWUS036ACH Driver Installer for RPi      ║")
    print("  ║         Chipset: Realtek RTL8812AU            ║")
    print("  ╚═══════════════════════════════════════════════╝")
    print(f"{NC}")
    print(f"  {BOLD}System Info{NC}")
    print(f"  {'─'*40}")
    print(f"  Kernel       : {kernel}")
    print(f"  Architecture : {arch}")
    print(f"  User         : {os.environ.get('SUDO_USER', 'root')}")
    print(f"  {'─'*40}\n")
    print(f"  {BOLD}This installer will:{NC}")
    print(f"  • Run pre-flight checks (kernel, headers, disk, internet)")
    print(f"  • Install build tools  (git, dkms, kernel headers, etc.)")
    print(f"  • Install wireless tools (aircrack-ng, iw, rfkill, etc.)")
    print(f"  • Patch Makefile for ARM architecture")
    print(f"  • Clone & build the RTL8812AU driver via DKMS")
    print(f"  • Load the driver and detect your adapter\n")


def confirm():
    answer = ""
    try:
        answer = input(f"{BOLD}  Proceed with installation? [y/N]: {NC}").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        print(f"\n{YELLOW}Installation cancelled.{NC}\n")
        sys.exit(0)
    if answer not in ("y", "yes"):
        print(f"\n{YELLOW}Installation cancelled.{NC}\n")
        sys.exit(0)
    print()


# ── Install steps ─────────────────────────────────────────

def apt_update():
    info("Updating package lists...")
    result = run("apt-get update -qq", check=False, capture=True)
    if result.returncode != 0:
        warn(f"apt-get update returned warnings:\n  {result.stderr.strip()}")
    else:
        success("Package lists updated.")


def install_packages(packages, label):
    """Install packages, skipping any that aren't available rather than failing hard."""
    info(f"Installing {label}...")
    available = []
    skipped   = []

    for pkg in packages:
        check = run(f"apt-cache show {pkg}", check=False, capture=True)
        if check.returncode == 0:
            available.append(pkg)
        else:
            skipped.append(pkg)
            warn(f"Package not available, skipping: {pkg}")

    if not available:
        warn(f"No packages available to install for: {label}")
        return

    cmd = ["apt-get", "install", "-y", "--no-install-recommends"] + available
    try:
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=300)
        if result.returncode != 0:
            error(f"Failed to install {label}.\n  Detail: {result.stderr.strip()}")
        success(f"{label} installed successfully." +
                (f" (Skipped: {', '.join(skipped)})" if skipped else ""))
    except subprocess.TimeoutExpired:
        error(f"Package installation timed out for {label}.")


def patch_makefile_for_arm():
    """
    Patch the driver Makefile for ARM/ARM64 RPi targets.

    Without this patch, the Makefile defaults to x86 (PC) config which
    causes build failures or produces a module that won't load on ARM.
    This is the most commonly missed step in manual installs.
    """
    info("Patching Makefile for ARM architecture...")
    makefile = os.path.join(DRIVER_DIR, "Makefile")
    arch = os.uname().machine  # e.g. aarch64, armv7l

    if not os.path.exists(makefile):
        warn(f"Makefile not found at {makefile}, skipping patch.")
        return

    with open(makefile, "r") as f:
        content = f.read()

    original = content

    if arch == "aarch64":
        # Disable x86 PC config, enable ARM64 RPi config
        content = content.replace(
            "CONFIG_PLATFORM_I386_PC = y",
            "CONFIG_PLATFORM_I386_PC = n"
        )
        content = content.replace(
            "CONFIG_PLATFORM_ARM64_RPI = n",
            "CONFIG_PLATFORM_ARM64_RPI = y"
        )
        info("Applied ARM64 patch.")
    elif arch.startswith("armv"):
        # Disable x86 PC config, enable ARM RPi config
        content = content.replace(
            "CONFIG_PLATFORM_I386_PC = y",
            "CONFIG_PLATFORM_I386_PC = n"
        )
        content = content.replace(
            "CONFIG_PLATFORM_ARM_RPI = n",
            "CONFIG_PLATFORM_ARM_RPI = y"
        )
        info("Applied ARM32 patch.")
    else:
        warn(f"Unknown architecture '{arch}', skipping Makefile patch.")
        return

    if content == original:
        warn("Makefile already patched or pattern not found — verify manually if build fails.")
    else:
        with open(makefile, "w") as f:
            f.write(content)
        success("Makefile patched for RPi ARM target.")


def patch_dkms_conf_for_arm():
    """
    Patch dkms.conf to pass ARCH to make for ARM builds.

    Without ARCH set in dkms.conf, DKMS may build with the wrong
    architecture assumption, causing undefined symbol errors at modprobe.
    """
    info("Patching dkms.conf for ARM ARCH...")
    conf_path = os.path.join(DRIVER_DIR, "dkms.conf")
    arch = os.uname().machine

    if arch not in ("aarch64", ) and not arch.startswith("armv"):
        warn(f"Not on ARM ({arch}), skipping dkms.conf patch.")
        return

    arch_str = "arm64" if arch == "aarch64" else "arm"

    if not os.path.exists(conf_path):
        warn("dkms.conf not found, skipping patch.")
        return

    with open(conf_path, "r") as f:
        content = f.read()

    # Inject ARCH= into the MAKE= line if not already there
    if f"ARCH={arch_str}" in content:
        info("dkms.conf already has ARCH set.")
        return

    patched = content.replace('MAKE="', f'MAKE="ARCH={arch_str} ')
    if patched == content:
        warn("Could not patch dkms.conf MAKE line — check manually if build fails.")
        return

    with open(conf_path, "w") as f:
        f.write(patched)
    success(f"dkms.conf patched with ARCH={arch_str}.")


def clone_or_update_repo():
    if os.path.isdir(DRIVER_DIR):
        warn(f"Driver source already exists at {DRIVER_DIR}. Pulling latest...")
        result = run(f"git -C {DRIVER_DIR} pull", check=False, capture=True)
        if result.returncode != 0:
            warn("Git pull failed. Removing and re-cloning...")
            try:
                shutil.rmtree(DRIVER_DIR)
            except Exception as e:
                error(f"Could not remove old driver directory: {e}")
            run(f"git clone {DRIVER_REPO} {DRIVER_DIR}")
    else:
        info("Cloning RTL8812AU driver from aircrack-ng/rtl8812au...")
        run(f"git clone {DRIVER_REPO} {DRIVER_DIR}")
    success(f"Driver source ready at {DRIVER_DIR}")


def parse_dkms_conf():
    conf_path = os.path.join(DRIVER_DIR, "dkms.conf")
    name, version = "rtl8812au", "1.0"
    if not os.path.exists(conf_path):
        warn(f"dkms.conf not found at {conf_path}, using defaults.")
        return name, version
    try:
        with open(conf_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("PACKAGE_NAME"):
                    name = line.split("=", 1)[1].strip().strip('"\'')
                if line.startswith("PACKAGE_VERSION") or line.startswith("MODULE_VERSION"):
                    version = line.split("=", 1)[1].strip().strip('"\'')
    except OSError as e:
        warn(f"Could not read dkms.conf: {e}. Using defaults.")
    return name, version


def install_dkms(package_name, version):
    dkms_src = f"/usr/src/{package_name}-{version}"

    result = run(f"dkms remove {package_name}/{version} --all", check=False, capture=True)
    if result.returncode == 0:
        warn("Removed existing DKMS entry.")

    if os.path.isdir(dkms_src):
        warn(f"Removing existing DKMS source tree: {dkms_src}")
        try:
            shutil.rmtree(dkms_src)
        except Exception as e:
            error(f"Failed to remove {dkms_src}: {e}")
    try:
        shutil.copytree(DRIVER_DIR, dkms_src)
    except Exception as e:
        error(f"Failed to copy driver source to {dkms_src}: {e}")

    steps = [
        ("Adding",    f"dkms add -m {package_name} -v {version}"),
        ("Building",  f"dkms build -m {package_name} -v {version}"),
        ("Installing",f"dkms install -m {package_name} -v {version}"),
    ]

    for label, cmd in steps:
        suffix = " (this may take several minutes...)" if label == "Building" else "..."
        info(f"{label} driver with DKMS{suffix}")
        result = run(cmd, check=False, capture=True, timeout=600)
        if result.returncode != 0:
            # Surface the DKMS make.log for easier debugging
            make_log = f"/var/lib/dkms/{package_name}/{version}/build/make.log"
            log_tail = ""
            if os.path.exists(make_log):
                try:
                    with open(make_log) as lf:
                        lines = lf.readlines()
                        log_tail = "".join(lines[-20:])
                except Exception:
                    pass

            error(
                f"DKMS {label.lower()} failed.\n"
                f"  stdout: {result.stdout.strip()}\n"
                f"  stderr: {result.stderr.strip()}"
                + (f"\n\n  Last 20 lines of make.log:\n{log_tail}" if log_tail else "")
            )

    success("Driver installed via DKMS!")


def load_module():
    info("Loading kernel module...")
    for mod in ("rtw_8812au", "8812au"):
        result = run(f"modprobe {mod}", check=False, capture=True)
        if result.returncode == 0:
            success(f"Module '{mod}' loaded successfully.")
            # Persist across reboots
            conf_file = "/etc/modules-load.d/rtl8812au.conf"
            try:
                with open(conf_file, "w") as f:
                    f.write(f"{mod}\n")
                info(f"Module set to auto-load on boot via {conf_file}")
            except Exception as e:
                warn(f"Could not write {conf_file}: {e}")
            return
    warn("Could not load module automatically.")
    warn("Try replugging the adapter, then run: sudo modprobe rtw_8812au")


def get_existing_interfaces():
    result = run("iw dev", check=False, capture=True)
    ifaces = set()
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("Interface"):
            ifaces.add(line.split()[1])
    return ifaces


def detect_interface(existing_ifaces=None):
    info("Scanning for wireless interfaces...")
    time.sleep(2)
    try:
        result = run("iw dev", check=False, capture=True)
        current = set()
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("Interface"):
                current.add(line.split()[1])

        new_ifaces = current - (existing_ifaces or set())

        if new_ifaces:
            iface = sorted(new_ifaces)[0]
            success(f"Adapter detected as interface: {BOLD}{iface}{NC}")
            return iface

        warn("No new adapter interface detected.")
        warn("Try replugging the AWUS036ACH and check with: iw dev")
        return "<your_interface>"
    except Exception as e:
        warn(f"Interface detection failed: {e}")
        return "<your_interface>"


# ── Usage instructions ────────────────────────────────────

def print_usage(iface):
    print()
    print(f"{GREEN}{'═'*50}{NC}")
    success(f"{BOLD}Installation complete!{NC}")
    print(f"{GREEN}{'═'*50}{NC}")
    print()
    print(f"{BOLD}Enable monitor mode (manual):{NC}")
    print(f"  sudo ip link set {iface} down")
    print(f"  sudo iw {iface} set monitor none")
    print(f"  sudo ip link set {iface} up")
    print(f"  iw {iface} info")
    print()
    print(f"{BOLD}Enable monitor mode (airmon-ng):{NC}")
    print(f"  sudo airmon-ng start {iface}")
    print()
    print(f"{BOLD}Verify module is loaded:{NC}")
    print(f"  lsmod | grep 8812")
    print()
    print(f"{BOLD}Check adapter:{NC}")
    print(f"  lsusb | grep -i realtek")
    print()
    if "<your_interface>" in iface:
        warn("Adapter not auto-detected. Replug it, then run: sudo modprobe rtw_8812au")
    print()


# ── Main ──────────────────────────────────────────────────

def main():
    check_root()
    print_banner()
    confirm()  # ← single question, then fully automated

    try:
        step(1, "Pre-flight checks")
        check_internet()
        check_disk_space()
        check_rpi5()              # warn & confirm before continuing on RPi 5
        check_kernel_stale()      # catch kernel/headers mismatch early
        check_usb_adapter()

        # Snapshot interfaces before we install anything
        existing_ifaces = get_existing_interfaces()

        step(2, "Update package lists")
        apt_update()

        step(3, "Install build dependencies")
        install_packages(get_build_deps(), "Build dependencies")

        step(4, "Install wireless tools")
        install_packages(WIRELESS_TOOLS, "Wireless tools")

        step(5, "Clone driver source")
        clone_or_update_repo()

        step(6, "Patch Makefile & dkms.conf for ARM")
        patch_makefile_for_arm()
        patch_dkms_conf_for_arm()

        step(7, "Build & install driver via DKMS")
        package_name, version = parse_dkms_conf()
        info(f"DKMS package: {package_name} v{version}")
        install_dkms(package_name, version)

        step(8, "Load kernel module")
        load_module()

        step(9, "Detect adapter interface")
        iface = detect_interface(existing_ifaces)

        print_usage(iface)

    except KeyboardInterrupt:
        print(f"\n\n{YELLOW}Installation interrupted by user.{NC}\n")
        sys.exit(1)
    except SystemExit:
        raise
    except Exception as e:
        print(f"\n{RED}[FATAL] Unexpected error:{NC} {e}")
        traceback.print_exc()
        print(f"\n{YELLOW}Please report this error with the output above.{NC}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
