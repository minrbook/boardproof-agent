# 第三方声明

本文件用于逐项列明本仓库引入的第三方库、外部工具与公开文件的许可、来源链接与归属。

Python 依赖列于 [pyproject.toml](pyproject.toml)。Python 依赖将限于与 Apache-2.0 兼容的许可证（例如 MIT、BSD、Apache-2.0、PSF）。外部进程调用的工具与所引用的公开文件，将附官方链接，并在需要时注明无背书声明。

不会在本仓库中 vendoring 仿真引擎源码或预编译二进制，也不会纳入商业闭源资产、厂商加密模型或版权标准数值表。

本项目主许可证为 Apache License 2.0，见根目录 [`LICENSE`](LICENSE)。

## Link to Video 案例

案例 5 用 Mark Dymek 的开源硬件 Link to Video 验证 BoardProof 的制造网表复算。上游硬件与文档采用 CERN-OHL-S-2.0。复现脚本按固定提交获取原始 KiCad 文件与 PCBWay 制造网表，并检查 SHA-256。BoardProof 仓库提供复算脚本、探针验收规格的生成逻辑和复算结果。 [上游许可证](https://github.com/danielboston38/linktovideo/blob/main/LICENSE.txt) · [OSHWA US002842](https://certification.oshwa.org/us002842.html) · [案例与固定版本](cases/case5_linktovideo_rework/README.md)

参赛演示引用 Mark Dymek 发布的 Link to Video 早期实物裸板照片，用于标注 C1、Q1 位号。照片在画面中单独署名。 [Mark Dymek 的项目画廊](https://hackaday.io/project/206552/gallery)
