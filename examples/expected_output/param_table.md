| 参数 | 取值 | 单位 | 作用对象 | 来源类型 | 来源定位 | 事实ID |
|---|---|---|---|---|---|---|
| GPU | RTX 3090 |  | 全部实验 | log | materials/train_log.txt:L2 | F001 |
| CUDA 版本 | 11.8 |  | 训练与测试 | log | materials/train_log.txt:L2 | F002 |
| PyTorch 版本 | 2.1.0 |  | 训练与测试 | log | materials/train_log.txt:L3 | F003 |
| Python 版本 | 3.10.9 |  | 训练与测试 | log | materials/train_log.txt:L3 | F004 |
| 单轮训练耗时 | 181 | s | 单个 epoch | log | materials/train_log.txt:L8 | F026 |
| 类别数 | 10 |  | 输出层 | config | materials/config.yaml.txt:L4; materials/model.py:L8 | F006 |
| 输入分辨率 | 32 | px | 训练与测试输入 | config | materials/config.yaml.txt:L8; materials/model.py:L9 | F007 |
| 批量大小 | 128 |  | 训练数据加载 | config | materials/config.yaml.txt:L9; materials/train_log.txt:L1 | F008 |
| 数据加载线程数 | 4 |  | 训练数据加载 | config | materials/config.yaml.txt:L10 | F009 |
| 训练轮数 | 100 | epoch | 训练 | config | materials/config.yaml.txt:L12; materials/train_log.txt:L1 | F010 |
| 初始学习率 | 0.1 |  | SGD | config | materials/config.yaml.txt:L14; materials/train_log.txt:L1 | F012 |
| 动量 | 0.9 |  | SGD | config | materials/config.yaml.txt:L15 | F013 |
| 权重衰减 | 0.0005 |  | SGD | config | materials/config.yaml.txt:L16 | F014 |
| 随机种子 | 42 |  | 训练 | config | materials/config.yaml.txt:L18; materials/run.sh.txt:L3 | F016 |
| dropout | 0.0 |  | 分类头 | code | materials/model.py:L5 | F018 |
| 启动脚本中的批量大小（与配置不一致） | 64 |  | run.sh.txt | script | materials/run.sh.txt:L3 | F030 |
| 图像总数 | 60000 | 张 | CIFAR-10 | data_doc | materials/README_dataset.md:L3 | F020 |
| 官方训练集规模 | 50000 | 张 | 官方训练划分 | data_doc | materials/README_dataset.md:L4; materials/train_log.txt:L4 | F021 |
| 官方测试集规模 | 10000 | 张 | 测试划分 | data_doc | materials/README_dataset.md:L4; materials/train_log.txt:L4 | F022 |
| 验证集规模 | 5000 | 张 | 从训练集中留出 | data_doc | materials/README_dataset.md:L5; materials/train_log.txt:L5 | F023 |
| 验证集留出随机种子 | 42 |  | 验证集划分 | data_doc | materials/README_dataset.md:L6; materials/train_log.txt:L5 | F024 |
| 随机裁剪填充 | 4 | px | 训练预处理 | data_doc | materials/README_dataset.md:L8 | F025 |
