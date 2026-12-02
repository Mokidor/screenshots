param(
    [Parameter(Mandatory = $true)]
    [string]$ImagePath,
    [string]$Lang = "zh-Hans-CN"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $ImagePath)) {
    throw "Image file not found: $ImagePath"
}

Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapTransform, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapInterpolationMode, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime] | Out-Null

$absPath = (Resolve-Path -LiteralPath $ImagePath).Path
$file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($absPath)) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])

$origW = [int]$decoder.PixelWidth
$origH = [int]$decoder.PixelHeight
# Upscale 2x for standard 1080p/1440p UI screenshots so 10-14px web fonts recognize accurately
$scale = if ($origH -le 1600 -and $origW -le 2600) { 2.0 } else { 1.0 }

if ($scale -gt 1.0) {
    $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
    $transform.ScaledWidth = [uint32]($origW * $scale)
    $transform.ScaledHeight = [uint32]($origH * $scale)
    $transform.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Cubic
    $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync(
        $decoder.BitmapPixelFormat,
        $decoder.BitmapAlphaMode,
        $transform,
        [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
        [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage
    )) ([Windows.Graphics.Imaging.SoftwareBitmap])
} else {
    $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
}

$language = New-Object Windows.Globalization.Language($Lang)
if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($language)) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
} else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

if ($null -eq $engine) {
    throw "Failed to initialize Windows.Media.Ocr.OcrEngine"
}

$ocrResult = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

$linesOut = @()
foreach ($line in $ocrResult.Lines) {
    $wordsOut = @()
    $minX = [double]::PositiveInfinity
    $minY = [double]::PositiveInfinity
    $maxX = 0.0
    $maxY = 0.0

    foreach ($w in $line.Words) {
        $r = $w.BoundingRect
        $rx = $r.X / $scale
        $ry = $r.Y / $scale
        $rw = $r.Width / $scale
        $rh = $r.Height / $scale
        if ($rx -lt $minX) { $minX = $rx }
        if ($ry -lt $minY) { $minY = $ry }
        if (($rx + $rw) -gt $maxX) { $maxX = $rx + $rw }
        if (($ry + $rh) -gt $maxY) { $maxY = $ry + $rh }
        $wordsOut += [ordered]@{
            text = $w.Text
            bbox = @(
                [Math]::Round($rx, 1),
                [Math]::Round($ry, 1),
                [Math]::Round($rw, 1),
                [Math]::Round($rh, 1)
            )
        }
    }

    if ($wordsOut.Count -gt 0) {
        $linesOut += [ordered]@{
            text  = $line.Text
            bbox  = @(
                [Math]::Round($minX, 1),
                [Math]::Round($minY, 1),
                [Math]::Round($maxX - $minX, 1),
                [Math]::Round($maxY - $minY, 1)
            )
            words = $wordsOut
        }
    }
}

$stream.Dispose()
$payload = [ordered]@{
    width  = $origW
    height = $origH
    scale  = $scale
    lines  = $linesOut
}
$payload | ConvertTo-Json -Depth 6 -Compress
