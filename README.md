# Inspeção visual com o Husky A200

Código e artefatos do TCC **Aplicação de Visão Computacional e Redes Neurais em Robótica Móvel para Identificação de Situações de Risco na Indústria**. Este repositório foi organizado a partir dos arquivos preservados no pen drive do projeto.

O sistema combina o Husky A200, ROS 2 Jazzy, navegação com Nav2 e um detector YOLO26n para observar pessoas, capacetes e coletes. A classe `fallen_person` foi usada na anotação para **qualquer pessoa fora da posição em pé**; sua detecção, por si só, não comprova uma queda. `colete` é o nome da classe nos pesos treinados e corresponde a *vest* no texto do trabalho.

## Conteúdo

| Pasta | Conteúdo |
| --- | --- |
| [`ros2_ws/src`](ros2_ws/src) | Pacotes ROS 2 de mensagens, detecção, regras de EPI, alertas e ronda |
| [`models`](models) | Pesos PyTorch, ONNX e OpenVINO exportados do treinamento |
| [`maps`](maps) | Mapa de ocupação e configuração YAML do ambiente experimental |
| [`results`](results) | Relatório, métricas e gráficos do treinamento e do teste |

O conjunto de imagens e as fotografias dos participantes não estão publicados aqui.

## Treinamento e resultados

Foram anotadas 922 imagens, divididas em 738 para treinamento, 92 para validação e 92 para teste. As anotações em polígonos foram convertidas em caixas delimitadoras para o primeiro treinamento de **detecção de objetos**. O teste, feito com entrada de 768 × 768 pixels, obteve mAP@0,50 de **0,901** e mAP@0,50:0,95 de **0,767**. A exportação OpenVINO disponível em [`models/best_openvino_model`](models/best_openvino_model) usa entrada de 640 × 640 pixels para inferência na CPU do robô. As medições de tempo presentes no relatório foram feitas no computador de treinamento, não no Husky.

Os detalhes por classe e as limitações da avaliação estão em [`results/RELATORIO_TREINAMENTO.md`](results/RELATORIO_TREINAMENTO.md). Os arquivos do modelo conservam os metadados e os termos de licença indicados pelo fornecedor Ultralytics; confira esses termos antes de redistribuir ou usar comercialmente os pesos.

## Pacotes e execução

O código foi preparado para ROS 2 Jazzy no Ubuntu 24.04. `husky_person_msgs` define a mensagem de detecção. `husky_person_patrol` contém os nós de percepção, combinação das classes, alertas e ronda por waypoints. Para compilar em uma instalação ROS 2 com as dependências de [`package.xml`](ros2_ws/src/husky_person_patrol/package.xml):

```bash
cd ros2_ws
colcon build --symlink-install
source install/setup.bash
```

Antes de iniciar no robô, ajuste os nomes dos tópicos, o namespace, os caminhos do modelo e mapa e os parâmetros da câmera em [`husky_ginasio.yaml`](ros2_ws/src/husky_person_patrol/config/husky_ginasio.yaml). O arquivo [`ginasio_waypoints.yaml`](ros2_ws/src/husky_person_patrol/config/ginasio_waypoints.yaml) contém **quatro pontos ilustrativos**, não a rota final validada no ginásio. Não inicie uma ronda autônoma com essas coordenadas sem conferi-las no mapa e no RViz.

O launch principal pode ser iniciado sem MQTT nem ronda automática:

```bash
ros2 launch husky_person_patrol ginasio_patrol.launch.py \
  model_path:=/caminho/para/models/best_openvino_model \
  enable_mqtt:=false start_patrol:=false
```

O limiar de confiança do detector está configurado em **0,70** nesta versão, valor adotado após os ensaios iniciais com 0,30 e falsos positivos. O resultado em operação depende também da câmera, iluminação, distância e associação entre pessoa e EPI.

Os componentes de MQTT e da interface web permanecem no código como implementação experimental. **Não há validação de armazenamento de ocorrências nem de funcionamento da interface gráfica** neste repositório. A visualização em tempo real das detecções no computador remoto foi a forma de acompanhamento empregada nos ensaios.

## Configuração local

Os endereços de rede e credenciais de exemplo devem ser substituídos na implantação. Não publique senhas, fotografias de participantes, bancos de ocorrências ou arquivos `.env` neste repositório. A comunicação entre o Husky e o computador remoto requer configuração compatível de ROS 2/DDS e conectividade na rede local.

## Verificação do código

O teste isolado da regra de associação pessoa/EPI pode ser executado com:

```bash
cd ros2_ws/src/husky_person_patrol
python3 -m pytest test/test_safety_logic.py
```

Esse teste não substitui a avaliação do detector e da navegação no robô.
