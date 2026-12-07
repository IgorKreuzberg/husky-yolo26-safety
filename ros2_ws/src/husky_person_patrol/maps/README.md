# Mapa do ginásio

Coloque aqui os dois arquivos gerados pelo `nav2_map_server`/`map_saver_cli`, por exemplo:

- `ginasio.yaml`
- `ginasio.pgm` (ou `ginasio.png`)

O mapa real não estava no material recebido, por isso nenhum mapa fictício foi gerado. Para iniciar o
map server por este pacote, use `start_map_server:=true map_yaml:=/caminho/ginasio.yaml`. Se a pilha Nav2
já inicia o mapa e AMCL, mantenha `start_map_server:=false` para não criar dois map servers.

