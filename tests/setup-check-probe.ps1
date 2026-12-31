param([Parameter(Mandatory=$true)][string]$Source, [ValidateSet('missing','ready','no-node')][string]$Scenario='missing')
$ErrorActionPreference = 'Stop'
$Source = (Resolve-Path -LiteralPath $Source).Path
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Source, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$text = [IO.File]::ReadAllText($Source)
# Preserve actual control flow; stub only external boundaries to prevent installs.
$functions = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in @('Find-Python','Find-Node','Install-Winget') }, $true)
foreach ($fn in ($functions | Sort-Object { $_.Extent.StartOffset } -Descending)) {
  if ($fn.Name -eq 'Find-Python') {
    $value = if ($Scenario -eq 'missing') { '$null' } else { "'Fixture-Python'" }
    $replacement = 'function Find-Python { return ' + $value + ' }'
  } elseif ($fn.Name -eq 'Find-Node') {
    $value = if ($Scenario -eq 'ready') { "'fixture-node'" } else { '$null' }
    $replacement = 'function Find-Node { return ' + $value + ' }'
  } else {
    $replacement = 'function Install-Winget { param($Id,$Label,$Url) Write-Host "SIDE_EFFECT install $Id"; return $false }'
  }
  $text = $text.Remove($fn.Extent.StartOffset, $fn.Extent.EndOffset - $fn.Extent.StartOffset).Insert($fn.Extent.StartOffset, $replacement)
}
$root = Split-Path -Parent (Split-Path -Parent $Source)
$text = $text.Replace('$Root = Split-Path -Parent $PSScriptRoot', ('$Root = ''' + $root.Replace("'", "''") + "'"))
function Fixture-Python {
  Write-Host ('PYTHON ' + ($args -join ' '))
  if ($args -notcontains '--check') { Write-Host 'SIDE_EFFECT setup' }
  $global:LASTEXITCODE = 0
}
function powershell { Write-Host 'SIDE_EFFECT bootstrap'; $global:LASTEXITCODE = 0 }
function Start-Process { throw 'Unexpected browser launch' }
Write-Host "SCENARIO $Scenario"
& ([scriptblock]::Create($text)) -Check -SkipLogin -NoStart
