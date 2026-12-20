<#
.SYNOPSIS
  Đóng gói IcebearSub theo cấu trúc Versioned Layout (Launcher + Updater + Core),
  mặc định xuất bản Portable (dist\IcebearSubPortable và file .zip) cùng gói cập nhật trong dist\update-assets\.
#>
param(
  [string]$BaseCore = "",
  [switch]$SkipSmokeTest,
  [switch]$SkipCoreBuild,
  [switch]$Portable = $true
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$DistRoot = Join-Path $Root "dist"
$CoreArtifact = Join-Path $DistRoot "IcebearSubCore"
$BootstrapDir = Join-Path $DistRoot "bootstrap"
$VersionedOutput = Join-Path $DistRoot "IcebearSub"
$PortableOutput = Join-Path $DistRoot "IcebearSubPortable"
$UpdateAssets = Join-Path $DistRoot "update-assets"

# Chạy lệnh Python và dừng ngay nếu mã thoát khác 0
function Invoke-CheckedPython {
  param([string[]]$Arguments, [string]$Label)
  & $Python @Arguments
  if ($LASTEXITCODE -ne 0) {
    throw "$Label failed with exit code $LASTEXITCODE."
  }
}

if (!(Test-Path -LiteralPath $Python -PathType Leaf)) {
  throw "Không tìm thấy môi trường .venv tại $Python"
}

foreach ($dir in ($BootstrapDir, $VersionedOutput, $UpdateAssets)) {
  if (Test-Path -LiteralPath $dir) {
    Remove-Item -LiteralPath $dir -Recurse -Force
  }
}
if ($Portable -and (Test-Path -LiteralPath $PortableOutput)) {
  Remove-Item -LiteralPath $PortableOutput -Recurse -Force
}
if (!$SkipCoreBuild -and (Test-Path -LiteralPath $CoreArtifact)) {
  Remove-Item -LiteralPath $CoreArtifact -Recurse -Force
}

$BuildMetadata = Join-Path $Root "build\release-metadata"
$VersionFile = Join-Path $BuildMetadata "IcebearSub-version.txt"
$CompliancePath = Join-Path $Root "build\release-compliance"
$BundledModelsPath = Join-Path $Root "build\bundled-models\speaker-identification"
$BundledOcrModelsPath = Join-Path $Root "build\bundled-models\subtitle-ocr"

if (!$SkipCoreBuild) {
Invoke-CheckedPython -Arguments @((Join-Path $PSScriptRoot "generate-version-resource.py"), "--output", $VersionFile) -Label "Version resource"
Invoke-CheckedPython -Arguments @((Join-Path $PSScriptRoot "generate-third-party-notices.py"), "--output", $CompliancePath) -Label "Third-party notices"
Invoke-CheckedPython -Arguments @((Join-Path $PSScriptRoot "prepare-bundled-speaker-model.py"), "--download") -Label "Speaker model"
Invoke-CheckedPython -Arguments @((Join-Path $PSScriptRoot "prepare-bundled-voice-profile.py"), "--download") -Label "Voice profile model"
Invoke-CheckedPython -Arguments @(
  "-c",
  "import shutil; from pathlib import Path; from icebearsub.core.model_integrity import verify_subtitle_ocr_models; from icebearsub.services.model_bootstrap import install_model_assets, required_assets; dst = Path(r'$BundledOcrModelsPath'); rt = Path(r'$Root\runtime\models\subtitle-ocr'); dst.mkdir(parents=True, exist_ok=True); (lambda: [shutil.copy2(rt/n, dst/n) for n in ('subtitle-det.onnx','subtitle-cls.onnx','subtitle-rec.onnx') if (rt/n).is_file()])() if rt.is_dir() else None; (verify_subtitle_ocr_models(dst) if all((dst/n).is_file() for n in ('subtitle-det.onnx','subtitle-cls.onnx','subtitle-rec.onnx')) else None); "
  "exec('''\ntry:\n    verify_subtitle_ocr_models(dst)\nexcept Exception:\n    assets = [a for a in required_assets('cpu') if a.component == 'subtitle-ocr']\n    install_model_assets(dst.parent, assets, progress=lambda *_a, **_k: None, verify_complete=lambda r: verify_subtitle_ocr_models(r / 'subtitle-ocr'))\n    verify_subtitle_ocr_models(dst)\n''')"
) -Label "Bundled OCR models"

$ArgsList = @(
  "-m", "PyInstaller",
  "--noconfirm", "--clean", "--windowed", "--onedir",
  "--name", "IcebearSubCore",
  "--distpath", $DistRoot,
  "--workpath", (Join-Path $Root "build\pyinstaller\work-core"),
  "--specpath", (Join-Path $Root "build\pyinstaller\spec"),
  "--icon", (Join-Path $Root "src\icebearsub\desktop\assets\branding\icebearsub.ico"),
  "--version-file", $VersionFile,
  "--paths", (Join-Path $Root "src")
)

$Excluded = @(
  "bokeh","cloakbrowser","cupy","dash","dask","distributed","django","flask",
  "IPython","ipywidgets","jupyter","jupyterlab","notebook","plotly","pytest",
  "sqlalchemy","tensorboard","tensorflow","torch.utils.tensorboard","tornado",
  "torch","torchaudio","torchvision","whisperx","pyannote","torchcodec",
  "transformers","accelerate","llama_cpp","ctranslate2","faster_whisper","demucs",
  "psutil","soundfile","rich","pygments","pandas","scipy","sklearn",
  "matplotlib","PySide6.QtWebEngineCore","PySide6.QtWebEngineQuick",
  "PySide6.QtWebEngineWidgets","PySide6.QtPdf","PySide6.QtPdfWidgets",
  "PySide6.QtQuick3D","PySide6.QtCharts","PySide6.QtLocation"
)
foreach ($m in $Excluded) { $ArgsList += @("--exclude-module", $m) }

$ArgsList += @(
  "--add-data", "$Root\src\icebearsub\desktop\qml;icebearsub\desktop\qml",
  "--add-data", "$Root\src\icebearsub\desktop\translations;icebearsub\desktop\translations",
  "--add-data", "$Root\src\icebearsub\desktop\assets\branding\icebearsub-mark.png;icebearsub\desktop\assets\branding",
  "--add-data", "$Root\src\icebearsub\desktop\assets\branding\icebearsub.ico;icebearsub\desktop\assets\branding",
  "--add-data", "$Root\src\icebearsub\desktop\assets\branding\startup-splash.bmp;icebearsub\desktop\assets\branding",
  "--add-data", "$Root\src\icebearsub\desktop\assets\voice_samples;icebearsub\desktop\assets\voice_samples",
  "--add-data", "$Root\src\icebearsub\assets\fonts;icebearsub\assets\fonts",
  "--add-data", "$Root\src\icebearsub\assets\subtitle-fonts.json;icebearsub\assets",
  "--add-data", "$Root\src\icebearsub\assets\translation;icebearsub\assets\translation",
  "--collect-all", "yt_dlp",
  "--collect-data", "certifi",
  "--collect-submodules", "mcp.server",
  "--collect-submodules", "mcp.client",
  "--copy-metadata", "mcp",
  "--copy-metadata", "mcp-types",
  "--additional-hooks-dir", "$Root\scripts\pyinstaller-hooks",
  "--hidden-import", "edge_tts",
  "--collect-all", "playwright",
  "--add-data", "$BundledModelsPath\wespeaker_en_voxceleb_resnet34.onnx;models\speaker-identification",
  "--add-data", "$BundledModelsPath\ecapa_voice_profile_q8.onnx;models\speaker-identification",
  "--add-data", "$BundledOcrModelsPath\subtitle-det.onnx;models\subtitle-ocr",
  "--add-data", "$BundledOcrModelsPath\subtitle-cls.onnx;models\subtitle-ocr",
  "--add-data", "$BundledOcrModelsPath\subtitle-rec.onnx;models\subtitle-ocr",
  "--collect-binaries", "onnxruntime",
  "--hidden-import", "onnxruntime",
  "--hidden-import", "icebearsub.engine.main",
  "--hidden-import", "icebearsub.pipeline.ocr_subtitle_extract",
  "--hidden-import", "icebearsub.pipeline.voice_sync",
  "--collect-submodules", "rapidocr",
  "--add-data", "$Root\.venv\Lib\site-packages\rapidocr\config.yaml;rapidocr",
  "--add-data", "$Root\.venv\Lib\site-packages\rapidocr\default_models.yaml;rapidocr",
  "--hidden-import", "omegaconf",
  "--hidden-import", "cv2",
  "--hidden-import", "pyclipper",
  "--hidden-import", "shapely",
  "--hidden-import", "icebearsub.pipeline.speaker_identity",
  "--hidden-import", "icebearsub.pipeline.speaker_runtime",
  "--hidden-import", "icebearsub.pipeline.omnivoice_tts",
  "--hidden-import", "icebearsub.services.douyin_channel_worker",
  "--hidden-import", "icebearsub.vendor.douyin_abogus",
  "--hidden-import", "icebearsub.vendor.douyin_sm3",
  "--add-data", "$Root\runtime\resource-pack-manifest.json;.",
  "$Root\icebearsub_desktop.py"
)

Invoke-CheckedPython -Arguments $ArgsList -Label "PyInstaller IcebearSubCore"

# Copy FFmpeg vào _internal\bin
$BinDest = Join-Path $CoreArtifact "_internal\bin"
New-Item -ItemType Directory -Path $BinDest -Force | Out-Null
$LocalBin = Join-Path $Root "runtime\bin"
if (Test-Path -LiteralPath (Join-Path $LocalBin "ffmpeg.exe") -PathType Leaf) {
  Copy-Item (Join-Path $LocalBin "*") $BinDest -Force
} else {
  $WinGetFfmpeg = Get-ChildItem -Path "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
  if (!$WinGetFfmpeg) { throw "Không tìm thấy ffmpeg.exe để đóng gói." }
  Copy-Item (Join-Path $WinGetFfmpeg.DirectoryName "ffmpeg.exe") (Join-Path $BinDest "ffmpeg.exe") -Force
  Copy-Item (Join-Path $WinGetFfmpeg.DirectoryName "ffprobe.exe") (Join-Path $BinDest "ffprobe.exe") -Force
}

# Copy legal & manifest vào CoreArtifact trước khi finalize
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $CoreArtifact "LICENSE.txt") -Force
Copy-Item (Join-Path $Root "NOTICE") (Join-Path $CoreArtifact "NOTICE.txt") -Force
Copy-Item (Join-Path $Root "legal") $CoreArtifact -Recurse -Force
Copy-Item (Join-Path $CompliancePath "THIRD_PARTY_NOTICES.md") $CoreArtifact -Force
Copy-Item (Join-Path $CompliancePath "licenses") (Join-Path $CoreArtifact "licenses") -Recurse -Force
Copy-Item (Join-Path $Root "runtime\ffmpeg-manifest.json") (Join-Path $CoreArtifact "FFMPEG-MANIFEST.json") -Force
Copy-Item (Join-Path $Root "runtime\third-party-sources-manifest.json") (Join-Path $CoreArtifact "THIRD-PARTY-SOURCES.json") -Force
Copy-Item (Join-Path $Root "runtime\resource-pack-manifest.json") (Join-Path $CoreArtifact "RESOURCE-PACKS.json") -Force

Invoke-CheckedPython -Arguments @(
  (Join-Path $PSScriptRoot "release-preflight.py"),
  "--artifact", $CoreArtifact,
  "--target-directory", $DistRoot,
  "--write", (Join-Path $CoreArtifact "INSTALL-REQUIREMENTS.json")
) -Label "Release preflight"

Invoke-CheckedPython -Arguments @(
  (Join-Path $PSScriptRoot "finalize-release.py"),
  "--artifact", $CoreArtifact,
  "--engineering"
) -Label "Finalize Core artifact"
} else {
Invoke-CheckedPython -Arguments @(
  (Join-Path $PSScriptRoot "finalize-release.py"),
  "--artifact", $CoreArtifact,
  "--engineering"
) -Label "Finalize Core artifact"
}

# Build Launcher + Updater
& (Join-Path $PSScriptRoot "build-bootstrap.ps1") -OutputDirectory $BootstrapDir -AllowUnsigned
if ($LASTEXITCODE -ne 0) { throw "Bootstrap build failed with exit code $LASTEXITCODE." }

# Ghép thành Versioned Layout tại dist\IcebearSub\ và xuất gói Full Update tại dist\update-assets\
New-Item -ItemType Directory -Path $UpdateAssets -Force | Out-Null
Invoke-CheckedPython -Arguments @(
  (Join-Path $PSScriptRoot "assemble-versioned.py"),
  "--core", $CoreArtifact,
  "--launcher", (Join-Path $BootstrapDir "IcebearSub"),
  "--updater", (Join-Path $BootstrapDir "IcebearSubUpdater"),
  "--output", $VersionedOutput,
  "--assets", $UpdateAssets,
  "--engineering"
) -Label "Assemble versioned layout"

if ($BaseCore) {
  $BaseResolved = [System.IO.Path]::GetFullPath($BaseCore)
  Invoke-CheckedPython -Arguments @(
    (Join-Path $PSScriptRoot "build-core-update.py"),
    "--target", $CoreArtifact,
    "--base", $BaseResolved,
    "--output", $UpdateAssets,
    "--engineering"
  ) -Label "Build delta update"
}

if (!$SkipSmokeTest) {
  $tmp = Join-Path $env:TEMP ("icebearsub-versioned-smoke-" + [guid]::NewGuid().ToString("N"))
  New-Item -ItemType Directory -Path $tmp -Force | Out-Null
  $prevHome = $env:ICEBEARSUB_HOME
  $prevQpa = $env:QT_QPA_PLATFORM
  try {
    $env:ICEBEARSUB_HOME = $tmp
    $env:QT_QPA_PLATFORM = "offscreen"
    $coreExe = Get-ChildItem -Path (Join-Path $VersionedOutput "versions") -Recurse -Filter "IcebearSubCore.exe" | Select-Object -First 1
    $proc = Start-Process -FilePath $coreExe.FullName -ArgumentList "--ui-smoke-test" -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw "Versioned Core UI smoke test failed with exit code $($proc.ExitCode)." }
  } finally {
    $env:ICEBEARSUB_HOME = $prevHome
    $env:QT_QPA_PLATFORM = $prevQpa
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
}

Write-Output "VERSIONED BUILD SUCCESS: $VersionedOutput"
Write-Output "UPDATE ASSETS: $UpdateAssets"

if ($Portable) {
  $AppVersion = (& $Python -c "import tomllib, pathlib; print(tomllib.loads((pathlib.Path(r'$Root') / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version'])").Trim()
  Copy-Item -LiteralPath $VersionedOutput -Destination $PortableOutput -Recurse -Force
  $PortableLauncher = Join-Path $PortableOutput "IcebearSub.exe"
  $initProc = Start-Process -FilePath $PortableLauncher -ArgumentList "--initialize", $AppVersion -Wait -PassThru -WindowStyle Hidden
  if ($initProc.ExitCode -ne 0) { throw "Portable initialization failed with exit code $($initProc.ExitCode)." }

  if (!$SkipSmokeTest) {
    $prevQpa = $env:QT_QPA_PLATFORM
    try {
      $env:QT_QPA_PLATFORM = "offscreen"
      $smokeProc = Start-Process -FilePath $PortableLauncher -ArgumentList "--ui-smoke-test" -Wait -PassThru -WindowStyle Hidden
      if ($smokeProc.ExitCode -ne 0) { throw "Portable launcher UI smoke test failed with exit code $($smokeProc.ExitCode)." }
    } finally {
      $env:QT_QPA_PLATFORM = $prevQpa
      $PortableRuntime = Join-Path $PortableOutput "runtime"
      if (Test-Path -LiteralPath $PortableRuntime) {
        Remove-Item -LiteralPath $PortableRuntime -Recurse -Force
      }
    }
  }

  $PortableZip = Join-Path $DistRoot "IcebearSub-$AppVersion-windows-x64-portable.zip"
  if (Test-Path -LiteralPath $PortableZip) { Remove-Item -LiteralPath $PortableZip -Force }
  Invoke-CheckedPython -Arguments @(
    "-c",
    "import pathlib, zipfile, sys; src=pathlib.Path(sys.argv[1]); dst=pathlib.Path(sys.argv[2]); z=zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED, compresslevel=6); [z.write(p, p.relative_to(src).as_posix()) for p in sorted(src.rglob('*')) if p.is_file()]; z.close()",
    $PortableOutput, $PortableZip
  ) -Label "Create portable zip"
  Write-Output "PORTABLE BUILD SUCCESS: $PortableOutput"
  Write-Output "PORTABLE ZIP: $PortableZip"
}

