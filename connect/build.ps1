[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Game,
    [string]$LoaderRoot = $Game,
    [switch]$Install
)
$ErrorActionPreference = 'Stop'
$managed = Join-Path $Game 'Deadstick - Bush Pilot Simulator_Data\Managed'
$assembly = Join-Path $managed 'Assembly-CSharp.dll'
if ((Get-FileHash -LiteralPath $assembly).Hash -ne '36E00FFA91EFF6FD3A4F5C5E951ECB50433AF76C865841FB51B0B0A10CD205AC') {
    throw 'This preview is tested with Deadstick demo build 27120041 only.'
}
$references = @('mscorlib','System','System.Core','Assembly-CSharp','netstandard',
    'UnityEngine','UnityEngine.CoreModule','UnityEngine.PhysicsModule','UnityEngine.IMGUIModule',
    'UnityEngine.InputLegacyModule','UnityEngine.TextRenderingModule') | ForEach-Object { '/reference:' + (Join-Path $managed "$_.dll") }
$references += '/reference:' + (Join-Path $LoaderRoot 'MelonLoader\net35\MelonLoader.dll')
$bin = New-Item -Path (Join-Path $PSScriptRoot bin) -ItemType Directory -Force
$dll = Join-Path $bin.FullName 'BleakrockConnect.dll'
$compiler = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $compiler /nologo /noconfig /nostdlib+ /target:library /optimize+ /warnaserror+ "/out:$dll" @references (Join-Path $PSScriptRoot 'Connect.cs') (Join-Path $PSScriptRoot 'Bridge.cs')
if ($LASTEXITCODE) { throw 'C# compilation failed.' }
& (Join-Path $PSScriptRoot 'archive.ps1')
if ($Install) {
    if (Get-Process -Name 'Deadstick - Bush Pilot Simulator' -ErrorAction SilentlyContinue) { throw 'Close Deadstick before updating.' }
    if (!(Test-Path (Join-Path $Game 'MelonLoader\net35\MelonLoader.dll'))) { throw 'Install MelonLoader first.' }
    $mods = New-Item -Path (Join-Path $Game Mods) -ItemType Directory -Force
    Copy-Item -LiteralPath $dll -Destination $mods.FullName
}
Get-FileHash -LiteralPath $dll
