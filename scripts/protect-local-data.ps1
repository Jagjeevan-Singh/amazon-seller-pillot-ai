[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$data = (Resolve-Path -LiteralPath (Join-Path $root 'data')).Path
if (-not $data.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The data directory must be inside SellerPilot.'
}
$current = [Security.Principal.WindowsIdentity]::GetCurrent().User
$allowed = @($current, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'),
                      [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
$items = @(Get-Item -LiteralPath $data) + @(Get-ChildItem -LiteralPath $data -File -Force)
foreach ($item in $items) {
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($item.FullName -ine $data -and -not $item.FullName.StartsWith($data + '\', [StringComparison]::OrdinalIgnoreCase))) {
        throw 'Resolve links and special files before adjusting permissions.'
    }
}
foreach ($item in $items) {
    if (-not $PSCmdlet.ShouldProcess($item.FullName, 'Restrict SellerPilot data ACL')) { continue }
    $acl = Get-Acl -LiteralPath $item.FullName
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($old in @($acl.GetAccessRules($true, $false, [Security.Principal.SecurityIdentifier]))) {
        $acl.RemoveAccessRuleSpecific($old)
    }
    $inheritance = if ($item.PSIsContainer) { 'ContainerInherit,ObjectInherit' } else { 'None' }
    foreach ($sid in $allowed) {
        $rule = [Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', $inheritance, 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $item.FullName -AclObject $acl
    $result = Get-Acl -LiteralPath $item.FullName
    $rights = $result.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    if (-not $result.AreAccessRulesProtected -or @($rights | Where-Object { $_.IdentityReference -notin $allowed }).Count) {
        throw 'The applied data ACL did not pass verification.'
    }
    Write-Output ('Protected and verified: ' + $item.Name)
}
