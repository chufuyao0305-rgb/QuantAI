# Ephemeral self-signed certificate. No certificate store or key files.
$key = [System.Security.Cryptography.RSA]::Create(2048)
$request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
    "CN=localhost", $key, "SHA256", [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san = [System.Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
$san.AddIpAddress([System.Net.IPAddress]::Loopback)
$request.CertificateExtensions.Add($san.Build())
$cert = $request.CreateSelfSigned([DateTimeOffset]::Now.AddMinutes(-5), [DateTimeOffset]::Now.AddDays(1))
$env:QA_DEV_CERT = $cert.ExportCertificatePem()
$env:QA_DEV_KEY = $key.ExportPkcs8PrivateKeyPem()
$key.Dispose()
$cert.Dispose()
