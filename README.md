# Terminal Studio

Terminal web com shells reais, sessões independentes e workspace de arquivos.

- Terminal interativo (xterm.js), entrada por teclado, Ctrl+C e redimensionamento.
- Até 20 shells em paralelo; sessões continuam ao trocar de aba ou fechar o navegador.
- Upload de vários arquivos ou pastas com a estrutura original. Python e JSONs ficam juntos.
- Editor UTF-8, criação, download e execução de scripts .py, .js, .mjs, .cjs e .sh.
- O botão Executar muda para a pasta do script antes de iniciá-lo, preservando referências relativas a JSONs.
- Acesso à API protegido por uma chave privada, definida em `TERMINAL_PASSWORD`.

## Railway

Use o Dockerfile, uma réplica, domínio HTTPS e volume montado em `/data`.
Defina `TERMINAL_PASSWORD` com pelo menos 20 caracteres (nunca faça commit da chave).
`PORT` é fornecida pelo Railway; `WORKSPACE_DIR` pode ser definido como `/data/workspace`.

O servidor é Linux: use `ls`, `pwd`, `python script.py`, `pip install pacote` etc.
O visual é semelhante a CMD, mas comandos exclusivos de Windows e arquivos .bat exigem Windows.
Python 3.12, Node.js, npm, git e compiladores estão incluídos na imagem.

Abra o domínio publicado, clique em **Conectar ambiente**, mantenha o próprio endereço do site e informe a chave.
Em **Meus arquivos**, envie todos os .py e .json juntos ou use **Enviar pasta**.
Clique no .py para editar e em **Executar** para iniciar na sessão selecionada.
O primeiro comando é executado na pasta do script; espere o shell estar livre antes de usar Executar novamente.

Para instalar dependências:

```sh
cd /data/workspace/seu_projeto
pip install -r requirements.txt
python -u mojoreels.py
```

Arquivos do workspace e pacotes Python instalados com pip são mantidos no volume.
Saídas de terminal ficam em um buffer de até 2 MB por sessão; exporte logs para guardá-los.
Processos e sessões terminam ao reiniciar ou republicar o servidor. Os arquivos são preservados quando há volume.
JSONs compartilhados continuam sendo os mesmos arquivos: evite scripts gravando simultaneamente no mesmo JSON sem coordenação.
Arquivos preparados sem conexão ficam somente na memória da aba até serem enviados; o navegador avisa ao sair.

## Executar localmente

```sh
python agent/terminal_agent.py
```

O iniciador abre o navegador e imprime uma chave temporária. Em Windows, instale `pywinpty` antes:

```bat
python -m pip install pywinpty
python agent\terminal_agent.py
```

Em Windows, o shell padrão é CMD. Em Linux/macOS, é Bash.

## Desenvolvimento

O frontend pronto está em `dist/`; os assets do xterm estão incluídos, com as licenças em `dist/vendor/`.
`npm ci` só é necessário para atualizar ou copiar novamente as dependências do frontend.

```sh
node --check dist/app.js
python -m unittest discover -s tests -v
```

O código do servidor não possui dependências Python em Linux. O terminal tem as permissões do usuário `terminal` dentro do contêiner; não há Docker socket ou credenciais de deploy expostas aos scripts.
