# Installation d'ARIA Share. Lancée par INSTALLER.bat ; on peut la relancer sans risque.
param(
    [switch]$Clavis,        # installe aussi CLAVIS
    [switch]$SansQuestion   # aucune question, ni raccourci, ni plugin (essais)
)

$racine = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $racine

function Write-Etape($texte) {
    Write-Host ""
    Write-Host "== $texte" -ForegroundColor Cyan
}

function Test-Oui($question, $defautOui = $false) {
    if ($SansQuestion) { return $false }
    $choix = if ($defautOui) { "O/n" } else { "o/N" }
    $reponse = Read-Host "$question ($choix)"
    if (-not $reponse) { return $defautOui }
    return $reponse -match '^[oOyY]'
}

function Stop-Installation($message) {
    Write-Host ""
    Write-Host $message -ForegroundColor Red
    Write-Host "Rien n'est cassé : règle le problème puis relance INSTALLER.bat."
    exit 1
}

function Test-Python312($chemin) {
    if (-not $chemin -or -not (Test-Path $chemin)) { return $false }
    & $chemin -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)"
    return $LASTEXITCODE -eq 0
}

function Find-Python {
    $candidats = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:ProgramFiles\Python312\python.exe",
        "C:\Python312\python.exe"
    )
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            $trouve = cmd /c "py -3.12 -c ""import sys; print(sys.executable)"" 2>nul"
            if ($trouve) { $candidats = @($trouve) + $candidats }
        } catch { }
    }
    foreach ($candidat in $candidats) {
        if (Test-Python312 $candidat) { return $candidat }
    }
    return $null
}

Write-Host "Installation d'ARIA Share" -ForegroundColor Green
Write-Host "Copilote vocal non officiel pour Star Citizen. Compte 5 à 15 minutes et 3 Go de place."
Write-Host "Réservé aux adultes. Avant de continuer, tu peux lire NOTICE.html (données, limites)."

Write-Etape "1/5  Python 3.12"
$python = Find-Python
if (-not $python) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Start-Process "https://www.python.org/downloads/release/python-31210/"
        Stop-Installation "Python 3.12 est nécessaire. Télécharge « Windows installer (64-bit) » sur la page qui vient de s'ouvrir, installe-le, puis relance."
    }
    if (-not (Test-Oui "Python 3.12 est nécessaire. L'installer maintenant ?" $true)) {
        Stop-Installation "Installation annulée : Python 3.12 manque."
    }
    winget install -e --id Python.Python.3.12 --scope user
    $python = Find-Python
    if (-not $python) { Stop-Installation "Python n'a pas été trouvé après l'installation. Redémarre le PC puis relance." }
}
Write-Host "Trouvé : $python"

Write-Etape "2/5  Bibliothèques (le plus long)"
$venvPython = "$racine\.venv\Scripts\python.exe"
if (-not (Test-Python312 $venvPython)) {
    & $python -m venv "$racine\.venv"
    if ($LASTEXITCODE -ne 0) { Stop-Installation "Impossible de créer le dossier .venv." }
}
& $venvPython -m pip install --quiet --disable-pip-version-check --upgrade pip
& $venvPython -m pip install --disable-pip-version-check -r "$racine\requirements.txt"
if ($LASTEXITCODE -ne 0) { Stop-Installation "Une bibliothèque n'a pas pu être installée (souvent : connexion internet ou antivirus)." }

Write-Etape "3/5  Voix (environ 800 Mo à télécharger, une seule fois)"
& $venvPython "$racine\tools\setup_models.py"
if ($LASTEXITCODE -ne 0) { Write-Host "Ce sera retenté au premier lancement." -ForegroundColor Yellow }

Write-Etape "4/5  Widgets Xeneon Edge et compléments"
& $venvPython "$racine\package_widget.py"

$avecClavis = $Clavis -or (Test-Oui "Installer aussi CLAVIS (affiche à quoi sert chaque bouton de ton HOTAS ou joystick) ?")
if ($avecClavis) {
    & $venvPython -m pip install --disable-pip-version-check -r "$racine\clavis\requirements.txt"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "CLAVIS n'a pas pu être installé ; ARIA, lui, est prêt." -ForegroundColor Yellow
        $avecClavis = $false
    }
}

if ((Test-Path "$env:APPDATA\HotSpot\StreamDock") -and (Test-Oui "StreamDock trouvé. Installer le plugin ARIA Share ?")) {
    & $venvPython "$racine\streamdock\install.py"
}

Write-Etape "5/5  Raccourcis"
if (-not $SansQuestion) {
    $shell = New-Object -ComObject WScript.Shell
    $bureau = [Environment]::GetFolderPath("Desktop")

    $raccourci = $shell.CreateShortcut("$bureau\ARIA Share.lnk")
    $raccourci.TargetPath = "$racine\.venv\Scripts\pythonw.exe"
    $raccourci.Arguments = "`"$racine\main.py`""
    $raccourci.WorkingDirectory = $racine
    $raccourci.Save()
    Write-Host "Raccourci « ARIA Share » créé sur le Bureau."

    if ($avecClavis) {
        $raccourci = $shell.CreateShortcut("$bureau\CLAVIS (ARIA Share).lnk")
        $raccourci.TargetPath = "$racine\clavis\Lancer CLAVIS.bat"
        $raccourci.WorkingDirectory = "$racine\clavis"
        $raccourci.WindowStyle = 7
        $raccourci.Save()
        Write-Host "Raccourci « CLAVIS (ARIA Share) » créé sur le Bureau."
    }
}

Write-Host ""
Write-Host "C'est installé." -ForegroundColor Green
if (Test-Oui "Lancer ARIA Share maintenant ?" $true) {
    Start-Process "$racine\.venv\Scripts\pythonw.exe" -ArgumentList "`"$racine\main.py`"" -WorkingDirectory $racine
}
exit 0
