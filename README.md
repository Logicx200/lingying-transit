# 凌影 · 空间站凌日月工具箱

## [▶ 打开在线工具箱 · 无需安装](https://logicx200.github.io/lingying-transit/)

在地图上搜索天宫（CSS）和国际空间站（ISS）的凌日、凌月带，沿线比较高度角和光照，选定机位后查看日月面轨迹、入出盘时刻、山脊遮挡与气象观测指数。**直接点击上方链接即可使用，不需要在本机启动 Python。**

### 如何规划一次拍摄

1. 打开「轨道与调相」，先核实官方 OEM 的生成时间与覆盖时段。界面为北京时间，文件原始时间和数据导出为 UTC。
2. 保持半径留空搜全国；或设定圆心、公里半径和最低高度角。点击一条带，拖动剖面滑杆，查看沿线情况。
3. 拖动、滚轮或框选放大。打开「图层」叠加街道、村镇名、水系、铁路与设施。手动机位使用 WGS84 坐标，不要直接填入 GCJ-02 或 BD-09 坐标。
4. 选「取中心线机位」或「地图选点」后查看机位轨迹；山脊和天气需要另行加载。单条或多条可导出 KML、GeoJSON、CSV；「导出图件」可下载 PNG。

> **安全提示：**观测或拍摄太阳必须使用合格的物镜前置太阳滤镜。请勿用裸眼、未防护的相机、望远镜或寻星镜看太阳。轨迹是预测，不是实测；出发前请复查星历和当地情况，不要在车道或受限区域布置器材。

### 星历如何更新？

- GitHub Actions 按计划每天尝试四次检查官方来源，并重新生成用于浏览器的日月位置及地球定向插值表。查看 [最近构建](https://github.com/Logicx200/lingying-transit/actions/workflows/pages.yml)。计划任务可能延迟或停用，并不保证 NASA 每次都发布新数据。
- 天宫使用[中国载人航天工程办公室 OEM](https://www.cmse.gov.cn/gfgg/zgkjzgdcs/)。ISS 核对 [NASA/JSC 的 TXT 与 XML](https://www.nasa.gov/general/spaceflight-nasa-gov-has-been-retired/) 的 `CREATION_DATE`。通常用 TXT；若 XML 更新或 TXT 校验失败，则尝试解析 XML。检查时间、文件生成时间和预报截止时间是三件不同的事。上游失败时优先保留可验证的旧快照，覆盖期外不外推。
- 网页“刷新站点快照”读取最近一次部署的数据，不是强制 NASA 更新。若官网已发布更新，可在官网获取文件，再手工导入 UTC、地心 J2000 的 CCSDS OEM 文本或 ZIP。导入和补录仅当前页面有效。线上部署包含的快照可能新于仓库中用于启动的基准文件。
- 已纳入 OEM 的机动按状态向量计算，不重复加算。未列明不表示无调相；未公开机动仅作假设模拟，不能把模拟线当成预报。

### 浏览器版与桌面版

网页版在 Web Worker 中计算。日月和旋转矩阵由 JPL DE421、Astropy、ERFA 及 IERS 生成，卫星位置使用分段 Hermite 插值，计入地球曲率、光行时和高度。全国概览 DEM 约 3–5 km；浏览器本地 DEM 只参与机位与山脊计算，不重绘全国中心线。Web 版支持常用单波段 GeoTIFF、BigTIFF、HGT，特殊投影、超大条带或多文件拼接建议使用桌面版。毫秒显示仅表示求解分辨率。山脊不含建筑、树木和折射，天气分数不是实测视宁度。

**隐私：**本地 DEM 和导入的 OEM 由浏览器直接读取，不上传至本站。地图、街路、地形联网补图会请求相应区域的瓦片；点选天气功能时才向 Open-Meteo 发送采样坐标。可关闭联网路网或精细地形。请勿提交私有 DEM、个人机位和服务凭据。

### 本地运行与维护

```sh
# 直接预览静态网页；不要用 file:// 打开
python -m http.server 8000 --bind 127.0.0.1 --directory docs
# 然后浏览 http://127.0.0.1:8000/
```

可选桌面版（建议 Python 3.11，先在项目虚拟环境中安装依赖）：

```sh
python -m pip install -r desktop/requirements.txt skyfield-data
python tools/desktop_data.py
python desktop/app.py
```

源码版不包含本地运行时和私有缓存。准备脚本下载 EGM96，复用已附的数据和简化 DEM；可导入自己的高程。`tools/refresh.py` 更新站点数据，`tools/check.py` 校验。使用 Bun 在 `tools/` 按锁文件安装依赖，运行 `bun build libs.js --target browser --format=iife --minify --outfile ../docs/static/libs.js` 可重建浏览器依赖。

### 数据及组件署名

- [NASA/JPL](https://ssd.jpl.nasa.gov/planets/eph_export.html) DE421、[IERS](https://www.iers.org/)、[NGA EGM96](https://cdn.proj.org/)、NASA/GSFC/Arizona State University [CGI Moon Kit](https://svs.gsfc.nasa.gov/4720/) · LROC，Ernie Wright。
- [Mapzen Terrain Tiles on AWS](https://registry.opendata.aws/terrain-tiles/)（访问日期 2026-12-23、24），[地形来源和署名](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)，NASA SRTM、USGS、GMTED2010、ETOPO1 等。DataV 行政轮廓和城市中心点仅为示意，Natural Earth 1:10m Roads 5.0.0 用于概略干线。
- [OpenFreeMap](https://openfreemap.org/) © [OpenMapTiles](https://openmaptiles.org/)，数据来自 [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)（ODbL）。影像 Esri 及其提供商；天气 [Open-Meteo](https://open-meteo.com/)（CC BY 4.0，免费接口限非商业使用）。
- [Leaflet 许可](docs/data/Leaflet-LICENSE.txt) · [浏览器依赖许可](docs/data/javascript-notices.txt)。各项数据及软件依其原许可使用。本项目非 NASA、CMSE 等机构的官方产品。
