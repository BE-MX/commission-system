"""Validate the MSI by extracting it into a clean directory, without installing a service."""
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

msi = Path("ArkPrint-1.2.2-x64.msi").resolve()
wix = Path(__file__).resolve().parents[2] / "tmp/ark-print-tools/wix.exe"
with TemporaryDirectory(dir=msi.parent) as tmp:
    folder = Path(tmp)
    subprocess.run([str(wix), "msi", "decompile", str(msi), "-x", "extract", "-o", "package.wxs"],
                   cwd=folder, check=True)
    tree = ElementTree.parse(folder / "package.wxs")
    package = tree.find(".//{*}Package")
    assert package.get("Version") == "1.2.2"
    assert package.get("UpgradeCode").strip("{}").upper() == "D2A19F46-0176-4D06-9999-A05BF471CF31"
    files = {row.get("Name"): row.get("Id") for row in tree.findall(".//{*}File")}
    assert set(files) == {"ArkPrint.exe", "ArkPrint.Service.exe", "pdfium.dll", "ThirdPartyNotices.txt", "Guide.txt"}
    for name, identity in files.items():
        assert (folder / "extract/File" / identity).read_bytes() == (msi.parent / name).read_bytes()
    cleanup = tree.find(".//{*}CustomAction[@Id='RemoveArkLoginTasks']")
    assert cleanup.get("ExeCommand") == "--remove-login-tasks"
    schedule = tree.find(".//{*}Custom[@Action='RemoveArkLoginTasks']")
    assert "NOT UPGRADINGPRODUCTCODE" in schedule.get("Condition")
    service = tree.find(".//{*}ServiceInstall")
    assert service.get("Name") == "ArkPrint" and service.get("Start") == "auto"
    assert service.get("Account") == r"NT AUTHORITY\LocalService"
    control = tree.find(".//{*}ServiceControl")
    assert control.get("Remove") == "uninstall" and control.get("Stop") == "both" and control.get("Start") == "install"
    assert tree.find(".//{*}RegistryKey[@ForceDeleteOnUninstall='yes']").get("Key") == r"SOFTWARE\LeShine\ArkPrint"
    assert {row.get("Directory") for row in tree.findall(".//{*}Shortcut")} == {"DesktopFolder", "ProgramMenuFolder"}
    print("MSI payload, service lifecycle, settings cleanup and shortcuts verified:", hashlib.sha256(msi.read_bytes()).hexdigest())
