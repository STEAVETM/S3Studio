# Windows PowerShell 5.1 or newer. Only the application-local SDK files are used.
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$work = Join-Path $repo 'work/v2032/native'
$dist = Join-Path $work 'dist'
New-Item -ItemType Directory -Path $dist -Force | Out-Null
$version = '1.0.4402.50'
$package = Join-Path $work "microsoft.web.webview2.$version.nupkg"
$url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
$digest = 'CE932A5FC2E49A050839434EEC3D31F8FF0B7CB8E2FFCC79CB541B256F4B1F2B'
if (!(Test-Path -LiteralPath $package)) {
    & curl.exe --proto '=https' --tlsv1.2 --fail --silent --show-error --location --output "$package.partial" $url
    if ($LASTEXITCODE -ne 0) { throw 'NuGet download failed' }
    if ((Get-FileHash -LiteralPath "$package.partial").Hash -ne $digest) { throw 'NuGet download checksum mismatch' }
    Move-Item -LiteralPath "$package.partial" -Destination $package
}
if ((Get-FileHash -LiteralPath $package).Hash -ne $digest) { throw 'Unexpected WebView2 package checksum' }
$checks = @{
    'Microsoft.Web.WebView2.Core.dll' = 'E0D7CE1A7CD11F5BA3CA15986EEF8FEE405B40B72AA69D0FA98030BAA910B9E7'
    'Microsoft.Web.WebView2.WinForms.dll' = '8427511721A4CB7ADA8D0E4466A46EF34106A20F9DFDF51F3FF0B12D969EC494'
    'WebView2Loader.dll' = 'AAB9CEDC175F7C4173A864E4D8B5708CCDE7A2BD5FD07EA7365E85944E6AAFF3'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($package)
$notice = @("Microsoft.Web.WebView2 $version", 'Publisher: Microsoft Corporation', $url,
            "NuGet package SHA-256: $digest", '', 'Redistributed SDK files (SHA-256)')
try {
    foreach ($name in 'lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll','runtimes/win-x64/native/WebView2Loader.dll','LICENSE.txt','NOTICE.txt') {
        $entry = $zip.GetEntry($name)
        $file = if ($name.EndsWith('.txt')) { "WebView2.$name" } else { $entry.Name }
        $target = Join-Path $dist $file
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
        $hash = (Get-FileHash -LiteralPath $target).Hash
        if ($name.EndsWith('.dll')) {
            $auth = Get-AuthenticodeSignature -LiteralPath $target
            if ($hash -ne $checks[$file] -or $auth.Status -ne 'Valid' -or
                $auth.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
                throw "Invalid checksum or Microsoft Authenticode signature for $file"
            }
        }
        $notice += "$hash  $name"
    }
} finally { $zip.Dispose() }
$notice += @('', 'The separately installed Evergreen WebView2 Runtime is required.',
             'https://developer.microsoft.com/microsoft-edge/webview2/',
             'https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution')
$notice | Set-Content -LiteralPath (Join-Path $dist 'WebView2.SOURCE.txt') -Encoding Ascii
$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$common = @('/nologo','/optimize+','/codepage:65001','/platform:x64','/langversion:5','/r:System.Drawing.dll')
$iconTool = Join-Path $work 'IconFactory.exe'
$icon = Join-Path $work 'S3Studio2.ico'
& $csc @common "/out:$iconTool" (Join-Path $PSScriptRoot 'IconFactory.cs')
if ($LASTEXITCODE -ne 0) { throw 'Icon compilation failed' }
& $iconTool $icon
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed' }
& $csc @common /r:System.Web.Extensions.dll /target:winexe "/out:$work/SetupPaths.exe" (Join-Path $PSScriptRoot 'SetupPaths.cs')
if ($LASTEXITCODE -ne 0) { throw 'Installer path helper compilation failed' }
$refs = @('/r:System.Windows.Forms.dll', '/r:System.Web.Extensions.dll',
          '/r:System.Net.Http.dll', '/r:System.Runtime.Serialization.dll',
          '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
          "/r:$dist/Microsoft.Web.WebView2.Core.dll", "/r:$dist/Microsoft.Web.WebView2.WinForms.dll")
$sources = @('Program.cs','Bootstrap.cs','Engine.cs','Workbench.cs','ProjectCenter.cs','Preferences.cs',
             'UpdateFeed.cs','UpdateDialog.cs','PatchDownload.cs') | ForEach-Object { Join-Path $PSScriptRoot $_ }
& $csc @common @refs /target:winexe "/out:$dist/S3Studio2.exe" "/win32icon:$icon" "/win32manifest:$PSScriptRoot/app.manifest" @sources
if ($LASTEXITCODE -ne 0) { throw 'Desktop host compilation failed' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'app.config') -Destination (Join-Path $dist 'S3Studio2.exe.config') -Force
Get-ChildItem -LiteralPath $dist -File | Select-Object Name,Length
