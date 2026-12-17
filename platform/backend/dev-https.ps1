# Ephemeral self-signed certificate. No certificate store or key files.
if ($env:QA_DEV_CERT -and $env:QA_DEV_KEY) { return }
if ($env:QA_DEV_CERT_FILE -and $env:QA_DEV_KEY_FILE -and (Test-Path -LiteralPath $env:QA_DEV_CERT_FILE) -and (Test-Path -LiteralPath $env:QA_DEV_KEY_FILE)) {
    $env:QA_DEV_CERT = Get-Content -LiteralPath $env:QA_DEV_CERT_FILE -Raw
    $env:QA_DEV_KEY = Get-Content -LiteralPath $env:QA_DEV_KEY_FILE -Raw
    return
}
$key = [System.Security.Cryptography.RSA]::Create(2048)
$request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
    "CN=localhost", $key, "SHA256", [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san = [System.Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
$san.AddIpAddress([System.Net.IPAddress]::Loopback)
$request.CertificateExtensions.Add($san.Build())
$cert = $request.CreateSelfSigned([DateTimeOffset]::Now.AddMinutes(-5), [DateTimeOffset]::Now.AddDays(1))
if ($cert.PSObject.Methods['ExportCertificatePem'] -and $key.PSObject.Methods['ExportPkcs8PrivateKeyPem']) {
    $env:QA_DEV_CERT = $cert.ExportCertificatePem()
    $env:QA_DEV_KEY = $key.ExportPkcs8PrivateKeyPem()
} else {
    function _QaDerLen([int]$n) {
        if ($n -lt 128) { return [byte[]]@([byte]$n) }
        $buf = New-Object System.Collections.Generic.List[byte]
        while ($n -gt 0) { $buf.Insert(0, [byte]($n -band 0xFF)); $n = $n -shr 8 }
        $buf.Insert(0, [byte](0x80 -bor $buf.Count))
        return [byte[]]$buf.ToArray()
    }
    function _QaDerTag([byte]$tag, [byte[]]$content) {
        $len = _QaDerLen $content.Length
        $out = New-Object byte[] (1 + $len.Length + $content.Length)
        $out[0] = $tag
        [Array]::Copy($len, 0, $out, 1, $len.Length)
        [Array]::Copy($content, 0, $out, 1 + $len.Length, $content.Length)
        return $out
    }
    function _QaDerInt([byte[]]$raw) {
        $i = 0
        while ($i -lt ($raw.Length - 1) -and $raw[$i] -eq 0) { $i++ }
        $trimmed = $raw[$i..($raw.Length - 1)]
        if ($trimmed[0] -ge 0x80) { $trimmed = [byte[]]@(0) + $trimmed }
        return _QaDerTag 0x02 $trimmed
    }
    function _QaToPem([string]$label, [byte[]]$der) {
        $b64 = [Convert]::ToBase64String($der, [System.Base64FormattingOptions]::InsertLineBreaks) -replace "`r`n", "`n"
        return "-----BEGIN $label-----`n$b64`n-----END $label-----`n"
    }
    $p = $key.ExportParameters($true)
    $pkcs1Body = [byte[]](
        (_QaDerInt ([byte[]]@(0))) +
        (_QaDerInt $p.Modulus) + (_QaDerInt $p.Exponent) + (_QaDerInt $p.D) +
        (_QaDerInt $p.P) + (_QaDerInt $p.Q) + (_QaDerInt $p.DP) + (_QaDerInt $p.DQ) + (_QaDerInt $p.InverseQ)
    )
    $pkcs1 = _QaDerTag 0x30 $pkcs1Body
    $rsaAlgId = [byte[]]@(0x30,0x0D,0x06,0x09,0x2A,0x86,0x48,0x86,0xF7,0x0D,0x01,0x01,0x01,0x05,0x00)
    $pkcs8 = _QaDerTag 0x30 ([byte[]]((_QaDerInt ([byte[]]@(0))) + $rsaAlgId + (_QaDerTag 0x04 $pkcs1)))
    $env:QA_DEV_CERT = _QaToPem "CERTIFICATE" $cert.RawData
    $env:QA_DEV_KEY = _QaToPem "PRIVATE KEY" $pkcs8
}
$key.Dispose()
$cert.Dispose()
