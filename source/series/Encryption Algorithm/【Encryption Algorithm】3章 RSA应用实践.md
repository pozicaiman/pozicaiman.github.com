---
title: 第3章 · RSA 应用实践
date: 2026-12-04 10:20:00
categories:
  - Encryption Algorithm
tags:
  - RSA
  - OpenSSL
  - Java
  - Python
order: 3
---

# 第3章 · RSA 应用实践

## 3.1 实践原则

本章示例遵循三条原则：

1. **算法固定**：加密使用 RSA-OAEP + SHA-256，签名使用 RSA-PSS + SHA-256；
2. **密钥不落地**：示例中的私钥文件仅用于本地演示，生产环境应使用 KMS/HSM；
3. **小数据加密**：示例只加密短消息，长数据使用 AES-GCM 混合加密。

## 3.2 OpenSSL 实操

### 3.2.1 生成密钥对

```bash
# 生成 3072 bit RSA 私钥（PKCS#8 格式）
openssl genpkey -algorithm RSA \
  -pkeyopt rsa_keygen_bits:3072 \
  -out private.pem

# 导出公钥
openssl pkey -in private.pem -pubout -out public.pem

# 查看密钥参数（n、e、d、p、q、CRT 参数）
openssl pkey -in private.pem -text -noout
```

说明：`genrsa` 仍可用，但 `genpkey` 是更通用的接口，推荐统一使用。

### 3.2.2 公钥加密与私钥解密（OAEP）

```bash
# 生成一段短消息
printf 'hello rsa oaep' > message.txt

# 公钥加密
openssl pkeyutl -encrypt \
  -pubin -inkey public.pem \
  -in message.txt -out message.enc \
  -pkeyopt rsa_padding_mode:oaep \
  -pkeyopt rsa_oaep_md:sha256 \
  -pkeyopt rsa_mgf1_md:sha256

# 私钥解密
openssl pkeyutl -decrypt \
  -inkey private.pem \
  -in message.enc -out message.dec \
  -pkeyopt rsa_padding_mode:oaep \
  -pkeyopt rsa_oaep_md:sha256 \
  -pkeyopt rsa_mgf1_md:sha256

cmp message.txt message.dec && echo "decrypt ok"
```

### 3.2.3 签名与验签（PSS）

```bash
# 私钥签名
openssl dgst -sha256 -sign private.pem \
  -sigopt rsa_padding_mode:pss \
  -sigopt rsa_pss_saltlen:-1 \
  -out message.sig message.txt

# 公钥验签
openssl dgst -sha256 -verify public.pem \
  -sigopt rsa_padding_mode:pss \
  -sigopt rsa_pss_saltlen:-1 \
  -signature message.sig message.txt
```

`saltlen:-1` 表示盐长度等于摘要长度（SHA-256 时为 32 字节），这是 PSS 的推荐配置。

### 3.2.4 常用排查命令

```bash
# 校验证书与私钥是否匹配（比较模数）
openssl x509 -noout -modulus -in cert.pem | openssl md5
openssl rsa  -noout -modulus -in private.pem | openssl md5

# 查看证书链
openssl verify -CAfile ca.pem cert.pem

# 查看密钥位长
openssl pkey -in private.pem -text -noout | head -1
```

## 3.3 Java（JCA）实践

### 3.3.1 生成密钥对

```java
KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
generator.initialize(3072, new SecureRandom());
KeyPair keyPair = generator.generateKeyPair();

PublicKey publicKey = keyPair.getPublic();
PrivateKey privateKey = keyPair.getPrivate();
```

### 3.3.2 公钥加密与私钥解密

```java
public static byte[] encrypt(PublicKey publicKey, byte[] plaintext) throws Exception {
    Cipher cipher = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
    cipher.init(Cipher.ENCRYPT_MODE, publicKey);
    return cipher.doFinal(plaintext);
}

public static byte[] decrypt(PrivateKey privateKey, byte[] ciphertext) throws Exception {
    Cipher cipher = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
    cipher.init(Cipher.DECRYPT_MODE, privateKey);
    return cipher.doFinal(ciphertext);
}
```

> 注意：部分 JDK 版本中 `OAEPWithSHA-256AndMGF1Padding` 的 MGF1 摘要默认是 SHA-1，跨语言互通时需要用 `OAEPParameterSpec` 显式指定 `MGF1ParameterSpec.SHA256`。

### 3.3.3 显式指定 OAEP 参数

```java
OAEPParameterSpec oaep = new OAEPParameterSpec(
        "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, PSource.PSpecified.DEFAULT);

Cipher cipher = Cipher.getInstance("RSA/ECB/OAEPPadding");
cipher.init(Cipher.ENCRYPT_MODE, publicKey, oaep);
byte[] ciphertext = cipher.doFinal(plaintext);
```

### 3.3.4 签名与验签（PSS）

```java
public static byte[] sign(PrivateKey privateKey, byte[] message) throws Exception {
    Signature signature = Signature.getInstance("RSASSA-PSS");
    signature.setParameter(new PSSParameterSpec(
            "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, 32, 1));
    signature.initSign(privateKey);
    signature.update(message);
    return signature.sign();
}

public static boolean verify(PublicKey publicKey, byte[] message, byte[] sig) throws Exception {
    Signature signature = Signature.getInstance("RSASSA-PSS");
    signature.setParameter(new PSSParameterSpec(
            "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, 32, 1));
    signature.initVerify(publicKey);
    signature.update(message);
    return signature.verify(sig);
}
```

## 3.4 Python（cryptography）实践

```python
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

# 生成 3072 bit 密钥
private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
public_key = private_key.public_key()

# OAEP 加密
ciphertext = public_key.encrypt(
    b"hello rsa oaep",
    padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=None,
    ),
)

plaintext = private_key.decrypt(
    ciphertext,
    padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=None,
    ),
)
assert plaintext == b"hello rsa oaep"

# PSS 签名
signature = private_key.sign(
    b"message",
    padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
    hashes.SHA256(),
)

public_key.verify(
    signature, b"message",
    padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
    hashes.SHA256(),
)
```

### 3.4.1 密钥序列化

```python
# 私钥 -> PKCS#8 PEM（生产环境必须加密保护）
pem = private_key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.BestAvailableEncryption(b"changeit"),
)

# 公钥 -> SubjectPublicKeyInfo PEM
pub_pem = public_key.public_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PublicFormat.SubjectPublicKeyInfo,
)
```

## 3.5 混合加密完整示例

```python
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

def hybrid_encrypt(public_key, data: bytes):
    dek = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    aes = AESGCM(dek)
    ciphertext = aes.encrypt(nonce, data, None)

    wrapped_dek = public_key.encrypt(
        dek,
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    return {"wrapped_dek": wrapped_dek, "nonce": nonce, "ciphertext": ciphertext}

def hybrid_decrypt(private_key, bundle):
    dek = private_key.decrypt(
        bundle["wrapped_dek"],
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    return AESGCM(dek).decrypt(bundle["nonce"], bundle["ciphertext"], None)
```

要点：

- DEK 每次随机生成，用完即弃；
- nonce 12 字节随机且不复用；
- 真实系统中还应加入 AAD（如消息头、业务标识）防止替换攻击。

## 3.6 证书与 TLS 场景

RSA 在 TLS 中的典型角色：

| 场景 | 说明 |
|---|---|
| RSA 密钥交换 | 早期 TLS 用 RSA 加密预主密钥，现已被视为不安全 |
| RSA 签名 | 服务器用 RSA 私钥签署握手参数，客户端用证书公钥验签 |
| 证书链 | CA 用 RSA 私钥签发证书，逐级验证到根证书 |
| 双向认证 | 客户端与服务端互相校验证书 |

现代 TLS 推荐使用 ECDHE 做密钥交换、RSA/ECDSA 做签名认证，避免 RSA 密钥交换的前向安全问题。

## 3.7 密钥格式速查

| 格式 | 内容 | 典型文件 |
|---|---|---|
| PKCS#1 | RSA 私钥（`BEGIN RSA PRIVATE KEY`） | `private.pem` |
| PKCS#8 | 通用私钥容器（`BEGIN PRIVATE KEY`） | `private.pem` |
| SPKI | 公钥（`BEGIN PUBLIC KEY`） | `public.pem` |
| X.509 | 证书（`BEGIN CERTIFICATE`） | `cert.pem` |
| JWK | JSON 结构密钥 | `key.json` |
| SSH | OpenSSH 公钥 | `id_rsa.pub` |

格式转换：

```bash
# PKCS#1 -> PKCS#8
openssl pkcs8 -topk8 -nocrypt -in rsa_private.pem -out private_pkcs8.pem

# 私钥 -> 公钥
openssl pkey -in private.pem -pubout -out public.pem
```

## 3.8 常见错误与排查

| 现象 | 常见原因 | 处理 |
|---|---|---|
| `data too large for key size` | 明文超过 RSA-OAEP 上限 | 改用混合加密 |
| 解密失败但长度正确 | 填充模式/摘要不一致 | 双方统一 OAEP 与 MGF1 参数 |
| Java 与 OpenSSL 互通失败 | Java 默认 MGF1 为 SHA-1 | 显式指定 `OAEPParameterSpec` |
| 验签偶发失败 | 换行/编码被改写 | 对原始字节签名，不传字符串 |
| 私钥加载失败 | 格式或密码错误 | 确认 PKCS#1/PKCS#8 与口令 |
| 性能骤降 | 4096 bit + 高并发 | 评估密钥长度，私钥运算下沉密码机 |

## 3.9 生产实践清单

- [ ] 新系统密钥长度 ≥ 3072 bit，禁止 1024 bit；
- [ ] 加密统一 OAEP-SHA256，签名统一 PSS-SHA256；
- [ ] 大文件一律走 AES-GCM + RSA 封装 DEK；
- [ ] 私钥存放在 KMS/HSM/TEE，不进入代码仓库与镜像；
- [ ] 密钥按用途隔离，具备轮换与吊销流程；
- [ ] 对解密失败统一返回模糊错误，防止填充探测；
- [ ] 记录密钥指纹与调用审计，定期做轮换演练；
- [ ] 评估后量子迁移计划，预留算法标识。

## 3.10 本章小结

本章覆盖了 RSA 从命令行到代码、从单块加密到混合加密的完整落地方式。实际项目中最容易出问题的往往不是数学，而是**填充参数不一致、私钥管理缺失、错误信息泄露**这三类工程细节。下一章将系统梳理 RSA 的固有不足与风险边界。
