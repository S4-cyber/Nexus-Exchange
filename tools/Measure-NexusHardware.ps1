<# Read-only owner-side capacity report. No driver/model launch, download, or upload.
   Run in a trusted local PowerShell session without changing execution policy.
   NvidiaCsv is optional text from a separately owner-invoked trusted driver utility.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ModelDirectory,
    [string]$NvidiaCsv
)
$ErrorActionPreference = 'Stop'
$culture = [Globalization.CultureInfo]::InvariantCulture
$captured = [DateTimeOffset]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.ffffffzzz', $culture)
if ($ModelDirectory -notmatch '^[A-Za-z]:[\\/]') {
    throw 'Select an absolute local model directory.'
}
$item = Get-Item -LiteralPath $ModelDirectory
if ($item.PSProvider.Name -ne 'FileSystem' -or -not $item.PSIsContainer -or
    ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Select an ordinary local model directory.'
}
$root = [IO.Path]::GetPathRoot($item.FullName)
$drive = [IO.DriveInfo]::new($root)
if ($drive.DriveType -ne [IO.DriveType]::Fixed) {
    throw 'Select a fixed local drive.'
}
$total = $null
$free = $null
try {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -Property TotalVisibleMemorySize,FreePhysicalMemory
    if ($null -ne $os.TotalVisibleMemorySize -and $null -ne $os.FreePhysicalMemory) {
        $t = [int64][Math]::Floor($os.TotalVisibleMemorySize / 1024)
        $f = [int64][Math]::Floor($os.FreePhysicalMemory / 1024)
        if ($t -ge 1 -and $f -ge 0 -and $f -le $t) { $total = $t; $free = $f }
    }
} catch {
    # Unknown is not sufficient capacity. Do not emit machine details or errors.
    $total = $null
    $free = $null
}
$cards = $null
if ($PSBoundParameters.ContainsKey('NvidiaCsv')) {
    if ([string]::IsNullOrWhiteSpace($NvidiaCsv) -or $NvidiaCsv.Length -gt 4096) {
        throw 'Invalid GPU capacity report.'
    }
    $lines = @($NvidiaCsv.Trim() -split '\r?\n')
    if ($lines.Count -gt 16) { throw 'Invalid GPU capacity report.' }
    $seen = @{}
    $cards = @(
        foreach ($line in $lines) {
            if ($line -notmatch '^\s*([0-9]{1,2})\s*,\s*([0-9]{1,11})\s*,\s*([0-9]{1,11})\s*$') {
                throw 'Invalid GPU capacity report.'
            }
            $slot = [int]$Matches[1]
            $memory = [int64]$Matches[2]
            $available = [int64]$Matches[3]
            if ($slot -gt 31 -or $seen.ContainsKey($slot) -or $memory -lt 1 -or
                $memory -gt (16L * 1024 * 1024) -or $available -gt $memory) {
                throw 'Invalid GPU capacity report.'
            }
            $seen[$slot] = $true
            [ordered]@{slot=$slot; backend='cuda'; total_mib=$memory; free_mib=$available}
        }
    )
}
$report = [ordered]@{
    schema=1
    captured_at=$captured
    logical_cpus=[Environment]::ProcessorCount
    ram_total_mib=$total
    ram_free_mib=$free
    disk_free_mib=[int64][Math]::Floor($drive.AvailableFreeSpace / 1MB)
    accelerators=$cards
}
ConvertTo-Json -InputObject $report -Depth 4 -Compress
