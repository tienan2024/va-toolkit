# VA AI 模型审核服务

工具箱 8.5.0 在用户主动操作时访问杭州镜像的 `/updates/va-toolkit/ai/v1/`。本目录提供 WSGI 后端。上线前只使用离线模块和本机训练。该服务和软件 OTA、工位模型库各自独立。

## 准备

1. 将与公版客户端摘要匹配的 glue.safetensors 和 joint.safetensors 放入私有目录，运行 `python packaging/build-glue.py release/ai --weights 私有目录`。将生成的 `va-defects-1.1.0.zip` 单独放进服务专用目录。请勿提交权重、访问码、样本或数据库。
2. 在服务器上用独立服务账号运行 WSGI 服务，设置 `VA_AI_ROOT` 指向仅服务账号和管理员可读写的目录。数据库和模块包均放在该目录中，禁止映射为静态站点。分别配置独立的 `VA_AI_READ_TOKEN` 和 `VA_AI_UPLOAD_TOKEN`，使用高强度随机访问码，可用字符为英文字母、数字、点、下划线和短横线，长度 16 到 256。上传码也可读取已发布资源。
3. 可在仓库根目录用 `gunicorn --bind 127.0.0.1:8912 server.ai_service:application` 启动。HTTPS 反向代理只向该服务转发上述路径，转发前去除前缀，保留 Authorization 请求头。限制请求体至 1024 KiB，配置访问频率和磁盘配额，避免记录访问码和请求体。客户端禁止跳转。
4. 使用测试提交验证只读权限、重复提交冲突和待审隔离，再向团队分发各自所需的访问码。

## 审核

在服务器本地使用相同的 `VA_AI_ROOT`。先运行 `python server/ai_service.py list` 查看编号、版本、摘要和状态。可用 `python server/ai_service.py export 12 candidate.safetensors` 将候选权重导出到新文件，在隔离环境验证模型质量。通过时运行 `python server/ai_service.py approve 12 --reviewer admin`，拒绝时将 approve 改为 reject。编号及审核人按实际填写。

客户端只能提交待审模型和读取已通过的模型。审核操作没有公网接口。已处理记录不能重复审核，同名同版本不能覆盖。模型与模块单独编号，模块更新需同步客户端支持的文件摘要和模型结构。
