# Terraform 纳管（import 现有资源）

## 目标

把「手工敲过、重建会丢」的云资源纳入代码：

| 云 | 资源 | 备注 |
|---|---|---|
| 华为 | VPC `vpc-default`、默认安全组、`kubespan-oci-talos4` 入站规则 | 已在 `huawei/main.tf` 用 `import` 块声明 |
| OCI | 安全列表（KubeSpan/Tailscale 规则） | 已在 `oci/main.tf` 用 `import` 块声明 |

ECS 实例、EIP、OCI 实例/VCN 等仍待纳管（见文末 TODO）。

## 流程

```bash
# 1) 校验（CI 已跑，无需凭证）
cd infra/terraform/huawei && terraform init -backend=false && terraform validate

# 2) 首次 import（有凭证时）
terraform init
terraform plan     # import 块会先生效，确认 diff
terraform apply    # 落 state（建议 backend 指 OBS/S3）

# 3) 之后只走 PR：改 tf -> plan 审阅 -> apply
```

state 建议放对象存储（华为用 OBS S3 兼容后端，OCI 用 Object Storage S3 兼容），避免本地丢失。

## TODO

- 华为：`huaweicloud_compute_instance`（ECS `58fc2143-cf32-4b88-9f03-09f944ac45de`）、`huaweicloud_vpc_eip`、子网
- OCI：`oci_core_instance`、`oci_core_subnet`、`oci_core_vcn`
- 把 `ip_allow` 规则按环境拆分（管理网/对端云各一条）
