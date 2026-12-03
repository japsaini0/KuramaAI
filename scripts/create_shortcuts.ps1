$ErrorActionPreference = "Stop"

$Root = "j:\Antigravity\AI"
$PythonW = Join-Path $Root ".venv\Scripts\pythonw.exe"
$RunScript = Join-Path $Root "run_kurama.py"
$IconPath = Join-Path $Root "assets\kurama.ico"
$AdminIconPath = Join-Path $Root "assets\kurama_admin.ico"

$DesktopDir = [Environment]::GetFolderPath("Desktop")
$StartMenuDir = [Environment]::GetFolderPath("Programs")

$WshShell = New-Object -ComObject WScript.Shell

function New-KuramaShortcut {
    param(
        [string]$ShortcutPath,
        [string]$Flag,
        [string]$Description,
        [string]$ShortcutIcon
    )
    $sc = $WshShell.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $PythonW
    $sc.Arguments = "`"$RunScript`" $Flag"
    $sc.WorkingDirectory = $Root
    $sc.IconLocation = "$ShortcutIcon,0"
    $sc.Description = $Description
    $sc.Save()
    Write-Host "Updated: $ShortcutPath -> $PythonW `"$RunScript`" $Flag"
}

New-KuramaShortcut -ShortcutPath (Join-Path $DesktopDir "Kurama.lnk") -Flag "--open" -Description "Launch Kurama Personal AI & Web Panel" -ShortcutIcon $IconPath
New-KuramaShortcut -ShortcutPath (Join-Path $StartMenuDir "Kurama.lnk") -Flag "--open" -Description "Launch Kurama Personal AI & Web Panel" -ShortcutIcon $IconPath
New-KuramaShortcut -ShortcutPath (Join-Path $StartMenuDir "Kurama Admin.lnk") -Flag "--open-admin" -Description "Launch KuramaBot Admin Panel" -ShortcutIcon $AdminIconPath
New-KuramaShortcut -ShortcutPath (Join-Path $Root "Kurama.lnk") -Flag "--open" -Description "Launch Kurama Personal AI & Web Panel" -ShortcutIcon $IconPath
New-KuramaShortcut -ShortcutPath (Join-Path $Root "Kurama Admin.lnk") -Flag "--open-admin" -Description "Launch KuramaBot Admin Panel" -ShortcutIcon $AdminIconPath
