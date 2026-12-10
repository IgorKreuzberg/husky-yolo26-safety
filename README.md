# Husky + YOLO26: detecção de situações de risco

Este é o código do meu TCC. Usei o Husky A200 para fazer uma ronda autônoma e analisar as imagens da câmera durante o percurso. O modelo procura pessoas, capacetes, coletes e pessoas fora da posição em pé.

O robô usa ROS 2 Jazzy e Nav2. O modelo é um YOLO26n exportado para OpenVINO, para rodar na CPU do Husky. O computador remoto recebe as imagens e permite acompanhar as detecções em tempo real.

## O que tem aqui

- [`ros2_ws/src`](ros2_ws/src): os pacotes ROS 2 de detecção, lógica de EPI, alertas e ronda por waypoints.
- [`models`](models): o modelo treinado e as versões exportadas para ONNX e OpenVINO.
- [`maps`](maps): o mapa usado nos testes.
- [`results`](results): métricas e gráficos do treinamento.

As fotos do dataset não estão neste repositório.

## O modelo

Treinei o detector com **922 imagens**: 738 para treino, 92 para validação e 92 para teste. As anotações foram feitas como polígonos e convertidas em caixas para este treinamento de detecção de objetos.

No teste com imagens de **768 × 768 pixels**, o modelo chegou a **0,901 de mAP@0,50** e **0,767 de mAP@0,50:0,95**. Para usar no robô, exportei uma versão OpenVINO com entrada de **640 × 640 pixels**. Os resultados por classe estão no [relatório de treinamento](results/RELATORIO_TREINAMENTO.md).

Alguns nomes vêm diretamente do dataset. `colete` é a classe do *vest*. `fallen_person` inclui qualquer pessoa que não esteja em pé. Isso não significa, necessariamente, que houve uma queda.

## Como começar

O projeto foi preparado para **ROS 2 Jazzy no Ubuntu 24.04**. Com as dependências do [`package.xml`](ros2_ws/src/husky_person_patrol/package.xml) instaladas, compile o workspace:

```bash
cd ros2_ws
colcon build --symlink-install
source install/setup.bash
```

Antes de rodar no seu robô, ajuste os tópicos, o namespace e os caminhos do mapa e do modelo em [`husky_ginasio.yaml`](ros2_ws/src/husky_person_patrol/config/husky_ginasio.yaml). Para iniciar sem MQTT e sem disparar a ronda:

```bash
ros2 launch husky_person_patrol ginasio_patrol.launch.py \
  model_path:=/caminho/para/models/best_openvino_model \
  enable_mqtt:=false start_patrol:=false
```

O arquivo de waypoints não é publicado no repositório. Defina e confira os pontos no seu mapa antes de iniciar a ronda. Salve as coordenadas em `ros2_ws/src/husky_person_patrol/config/ginasio_waypoints.yaml` ou informe outro caminho com o argumento `waypoints_file` no launch. Mantenha `start_patrol:=false` até validar a rota no RViz.

Nos testes, aumentei o limiar de confiança de **0,30 para 0,70** para reduzir os falsos positivos. O valor atual no código é 0,70.

## O que ainda é experimental

O código de MQTT e da interface web está aqui porque faz parte do desenvolvimento, mas **o registro de ocorrências na interface não foi validado**. O que foi acompanhado nos testes foram as detecções em tempo real no computador remoto.

Os pesos do modelo mantêm os metadados e os termos de licença da Ultralytics. Confira esses termos antes de redistribuir ou usar os pesos comercialmente.
