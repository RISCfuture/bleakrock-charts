# Package the tested binary without rebuilding or requiring the game to be closed.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$bin = Join-Path $PSScriptRoot 'bin'
$archive = Join-Path $bin 'Bleakrock-Connect.zip'
$temp = Join-Path $bin ([IO.Path]::GetRandomFileName())
try {
    $zip = [IO.Compression.ZipFile]::Open($temp, [IO.Compression.ZipArchiveMode]::Create)
    try {
        # Explicit names keep game assemblies and other build outputs out of the ZIP.
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, (Join-Path $bin 'BleakrockConnect.dll'), 'Mods/BleakrockConnect.dll')
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, (Join-Path $PSScriptRoot 'README.md'), 'README.md')
    } finally {
        $zip.Dispose()
    }
    Move-Item -LiteralPath $temp -Destination $archive -Force
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
}
Get-FileHash -LiteralPath $archive
