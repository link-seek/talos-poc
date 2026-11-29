# OCI 资源纳管（import 现有）。只覆盖安全列表（KubeSpan/Tailscale 规则所在）。
terraform {
  required_version = ">= 1.6.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 6.0"
    }
  }
}

variable "tenancy_ocid" {
  type = string
}
variable "user_ocid" {
  type = string
}
variable "fingerprint" {
  type = string
}
variable "private_key_path" {
  type = string
}
variable "compartment_ocid" {
  type = string
}
variable "vcn_id" {
  type = string
}
variable "region" {
  type    = string
  default = "ap-tokyo-1"
}

provider "oci" {
  tenancy_ocid     = var.tenancy_ocid
  user_ocid        = var.user_ocid
  fingerprint      = var.fingerprint
  private_key_path = var.private_key_path
  region           = var.region
}

resource "oci_core_security_list" "poc" {
  compartment_id = var.compartment_ocid
  vcn_id         = var.vcn_id
  display_name   = "Default Security List for vcn-xyc"

  ingress_security_rules {
    protocol = "17"
    source   = "129.203.168.107/32"
    udp_options {
      destination_port_range {
        min = 51820
        max = 51820
      }
    }
  }
}

import {
  to = oci_core_security_list.poc
  id = "ocid1.securitylist.oc1.ap-tokyo-1.aaaaaaaavuqilwikuthemakumjdreic5hgha3ji2copu4lswogi25fzqlwea"
}
