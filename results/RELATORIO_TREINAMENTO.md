# Relatório do treinamento — YOLO26n EPI/Husky

Data: 26 de outubro de 2026

## Dataset

- 922 imagens anotadas;
- treino: 738 imagens;
- validação: 92 imagens;
- teste: 92 imagens;
- 2.414 instâncias no total;
- classes: `colete`, `fallen_person`, `helmet` e `person`;
- nenhuma imagem exatamente duplicada entre treino, validação e teste.

As anotações do Roboflow foram exportadas como polígonos para segmentação. Para treinar o modelo de detecção, cada polígono foi convertido em sua menor caixa delimitadora. Os polígonos originais foram preservados nas pastas `labels_segmentation`.

| Classe | Treino | Validação | Teste | Total |
|---|---:|---:|---:|---:|
| colete | 695 | 96 | 107 | 898 |
| fallen_person | 727 | 97 | 93 | 917 |
| helmet | 191 | 29 | 27 | 247 |
| person | 283 | 35 | 34 | 352 |

## Configuração

- modelo inicial: YOLO26n pré-treinado;
- resolução: 768 × 768;
- lote: seleção automática para aproximadamente 80% da VRAM;
- máximo: 200 épocas;
- early stopping: 40 épocas sem melhora;
- precisão mista: habilitada;
- seed: 42;
- cache: disco;
- aumento: mosaic, variação HSV, escala, translação e espelhamento horizontal;
- GPU de treinamento: NVIDIA GeForce RTX 5080.

O treinamento foi encerrado automaticamente após 169 épocas. A melhor leitura direta da tabela de validação ocorreu na época 129, com mAP50-95 de 0,7596. O checkpoint selecionado pelo Ultralytics foi salvo como `best.pt`.

## Resultado no conjunto de teste

| Classe | Precisão | Recall | mAP50 | mAP50-95 |
|---|---:|---:|---:|---:|
| Todas | 0,882 | 0,897 | 0,901 | 0,767 |
| colete | 0,890 | 0,831 | 0,857 | 0,645 |
| fallen_person | 0,888 | 0,914 | 0,937 | 0,861 |
| helmet | 0,859 | 0,902 | 0,873 | 0,705 |
| person | 0,893 | 0,941 | 0,937 | 0,857 |

O teste contém 92 imagens e 261 objetos. `fallen_person` apresentou recall de 91,4%, enquanto `helmet` apresentou 90,2%. A classe mais difícil foi `colete`, especialmente na localização precisa da caixa, refletida pelo mAP50-95 de 0,645.

## Exportação e escolha da resolução de implantação

- `best.pt`: checkpoint PyTorch para validação, continuação e exportação no dispositivo-alvo;
- `yolo26n_epi_640.onnx`: modelo portátil com entrada fixa 640 × 640;
- `best_openvino_model`: modelo OpenVINO FP16 recomendado para o Intel Core i3;
- saída dos modelos: `(1, 300, 6)` com caixas, confiança e classe;
- tamanho: aproximadamente 9,4 MB em ONNX e 5,0 MB em OpenVINO FP16.

| Resolução | Precisão | Recall | mAP50 | mAP50-95 | inferência CPU* |
|---:|---:|---:|---:|---:|---:|
| 768 | 0,882 | 0,897 | 0,901 | 0,767 | 21,6 ms (ONNX) |
| 640 | 0,903 | 0,889 | 0,896 | 0,762 | 13,1 ms (ONNX) / 11,3 ms (OpenVINO) |
| 512 | 0,914 | 0,853 | 0,893 | 0,742 | 12,1 ms (PyTorch) |

\* Medições no computador de treinamento com Intel Core i7-12700F, não no Husky. A medição final precisa ser repetida no Core i3 embarcado. A resolução 640 foi escolhida porque perdeu somente 0,005 de mAP50-95 em relação a 768. Em 512, o recall global caiu para 0,853 e o recall de `colete` caiu para 0,700.

O computador embarcado informado possui Intel Core i3-9100TE (9ª geração) e 16 GB de RAM, sem Jetson. Assim, TensorRT/CUDA não fazem parte da implantação. O OpenVINO foi escolhido por ser otimizado para CPU Intel; o modelo usa forma estática e modo de baixa latência. O nó ROS 2 foi configurado inicialmente para 5 Hz para preservar recursos para Nav2, câmera e sensores.

## Limitações e próximos testes

- Algumas anotações são semanticamente ambíguas: há pessoas sentadas/inclinadas marcadas como `fallen_person` e casos no chão marcados como `person`.
- Capacete é a classe com menos exemplos e 168 de suas 247 caixas ocupam menos de 1% da área da imagem.
- Não foram encontradas duplicatas exatas entre splits, mas imagens consecutivas do mesmo cenário podem produzir correlação. Para uma avaliação acadêmica mais rigorosa, a divisão deve ser refeita por sequência, dia ou participante.
- As classes atuais detectam EPI e pessoa separadamente. Para afirmar que uma pessoa específica está usando o EPI, será necessário criar e avaliar uma regra de associação espacial ou redefinir as classes.
- A taxa real, temperatura e uso de CPU precisam ser medidos no Husky com Nav2 e sensores ativos. Se 640 não sustentar 5 Hz, reduzir primeiro a frequência; usar 512 somente após aceitar e documentar a perda de recall.
- INT8 pode ser avaliado futuramente, mas exige calibração e nova medição de precisão por classe; não deve substituir FP16 sem validar sobretudo `fallen_person`, `helmet` e `colete`.
