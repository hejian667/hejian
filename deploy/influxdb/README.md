# InfluxDB 初始化

开发模式使用临时本地实例和本地 MySQL。硬件链路通过独立的 InfluxDB 2.x 保存时序数据。

```powershell
docker compose --env-file .env.local -f deploy/docker-compose.yml up -d influxdb
```

初始化用户、密码、组织、存储桶和令牌通过项目根目录 `.env.local` 中的
`DOCKER_INFLUXDB_INIT_*` 项指定。将初始化的组织、存储桶和服务端令牌填写到
`AGRI_INFLUX_*` 项。配置只在存储卷首次创建时生效。

