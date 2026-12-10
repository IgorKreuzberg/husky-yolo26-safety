# Husky A200: navegação e detecção visual

Código e arquivos relacionados ao TCC de Igor Felipe Kreuzberg. O Husky A200 percorre o ambiente com o Nav2. Durante a ronda, a câmera fornece imagens para um modelo YOLO26n, que identifica pessoas, capacetes, coletes e pessoas fora da posição em pé. As detecções podem ser vistas em tempo real no computador remoto.

## Arquivos

- `ros2_ws/src/husky_person_patrol`: nó ROS 2 que executa o detector e associa os EPIs às pessoas.
- `models`: pesos treinados e versões exportadas do modelo.
- `maps`: mapa do ambiente experimental.
- `results`: métricas e gráficos do treinamento.

As imagens do dataset não estão neste repositório. A classe `fallen_person` representa pessoas fora da posição em pé; não confirma que houve uma queda.

## Executar o detector

O pacote foi preparado para ROS 2 Jazzy no Ubuntu 24.04. Com as dependências ROS 2 e Python instaladas:

    cd ros2_ws
    colcon build --symlink-install
    source install/setup.bash
    ros2 launch husky_person_patrol detector.launch.py

Confira o caminho do modelo, o tópico da câmera e o namespace em `ros2_ws/src/husky_person_patrol/config/husky_ginasio.yaml`. O detector publica a imagem com as marcações em `/a200_1077/person_detector/debug/compressed`. A navegação é iniciada separadamente pelos pacotes do Nav2/Clearpath.

O limiar de confiança usado na configuração é 0,70. Os resultados do treinamento estão em `results/RELATORIO_TREINAMENTO.md`.
