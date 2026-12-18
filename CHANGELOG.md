# Changelog

Todas as mudancas relevantes deste projeto serao registradas neste arquivo.

O formato segue a ideia de uma secao "Nao publicado" para mudancas ainda nao
lancadas e secoes versionadas quando uma release for publicada.

## Nao publicado

### Corrigido

- Com Ollama, `--performance-profile auto` não troca mais para `low` só porque o modelo local é lento (#442): faz um único
  pedido de teste, espera até 180 s pela resposta, mantém `standard` se ela vier certa e mostra quanto o pedido levou.

- As orientações da CLI agora informam o modelo ausente em simulações, listam os quatro tradutores e indicam
  a política remota correta; o assistente repete idiomas inválidos e avisa sobre códigos não listados (#459).

- A revisão por IA envia apenas regras do glossário cujos termos correspondem ao trecho, respeitando limites
  de palavras e maiúsculas quando configurado (#458). Antes, `art` também era enviado para `party`.

- Um glossário grande não deixa mais a tradução lenta (#457). Acima de 500 termos, cada trecho preparava de novo todos
  os termos: com 1000, eram cerca de 67 ms por trecho, agora 1 ms. O texto traduzido não muda.

- Um comentário ou instrução de processamento no meio de um parágrafo não divide mais a frase em dois trechos
  traduzidos sem contexto (#452). Ele fica protegido dentro do trecho e volta ao mesmo lugar; comentários entre
  blocos continuam iguais. Só esses parágrafos são pedidos de novo ao tradutor; os demais seguem vindo do cache.

- Uma opção no lugar errado não é mais ignorada em silêncio (#455). `ayvu --translator ollama translate livro.epub`
  traduzia com outro tradutor; agora `--translator`, `--model`, `--url` e `--preview` antes de um comando são recusadas,
  e a mensagem diz se a opção vai depois dele. `--max-cost`, `--no-batch`, `--style` e `--style-note` depois de
  `translate` ou `resume` explicam que vão antes do comando, e a ajuda dos dois também. Antes de um comando que não as
  usa, como `inspect`, elas geram um aviso.

- Quando a memória aprovada está em uso por outro comando, a tradução informa que é preciso
  aguardar e repetir, em vez de mostrar uma falha genérica (#441).

- Blocos de código (`<pre>`) mantêm o recuo no livro traduzido (#447). Em código com realce de sintaxe, o recuo fica em
  trechos só de espaços entre os `<span>`, e o leitor XML os reduzia a um caractere: o código saía sem recuo (e um
  Python, por exemplo, deixava de ser válido). Os textos traduzidos não mudam.

- O `--dry-run` não diz mais "Nothing was sent" quando enviou texto (#446). Com o consentimento já registrado para
  o livro, a chave e `--network-policy remote`, ele envia o texto à Anthropic ou à OpenAI só para contar os tokens;
  agora o relatório diz isso, com o endereço e o número de pedidos. Os guias, que afirmavam que um `--dry-run`
  nunca envia nada, foram corrigidos.

- EPUB 3 com áudio, vídeo ou fonte remota no manifesto passa pela verificação inicial; esses recursos
  não são baixados. Antes, o livro era recusado como ilegível (#451). A validação do livro
  traduzido também aceita esses recursos, em vez de avisar que não conseguiu abrir o arquivo.

- Chamadas remotas não são mais reenviadas quando a conexão cai depois do envio (#449): a entrega fica
  desconhecida e a reserva inteira continua contada no teto de custo. POSTs só repetem falhas comprovadas
  antes do envio; respostas 5xx também não repetem. Credenciais com caracteres invisíveis, não ASCII ou
  espaços são recusadas antes de qualquer pedido, com orientação sobre a variável de ambiente e sem
  expor a chave; erros inesperados do transporte passam a ter um código seguro, sem traceback da chave.

- Palavras não saem mais coladas quando um trecho longo é dividido (#450). Um texto maior que o limite de pedaço
  (3000 caracteres, 1500 no perfil `low`) e sem `.`, `!` ou `?` — versos com quebra de linha, listas, falas que
  terminam em `.”` — era dividido por palavras, e o espaço entre os pedaços sumia (`line387line388`); o espaço no
  início de uma frase longa também. Agora juntar os pedaços devolve o texto, e cada resposta mantém o espaço externo
  do seu pedaço mesmo quando o tradutor o remove. Como os pedidos mudam, a revisão de chunking sobe para 2:
  **traduções já guardadas no cache não são reaproveitadas** (com provedores pagos, isso tem custo).

- Tradução e retomada recusam bancos de projeto danificados com orientação de recuperação manual (#448).
  Uma checagem limitada antes de preparar o provedor evita pedidos pagos quando o dano já existe,
  inclusive com cache completo. Falhas de integridade durante a execução mantêm seu diagnóstico;
  a pasta e os backups são preservados, sem reparo automático. As aberturas rotineiras continuam sem
  varredura completa e a identidade do cache permanece a mesma.

- Os erros da verificação inicial de EPUB e cache mostram códigos curtos em vez de caminhos privados e mensagens
  internas de exceção (#454).

- O glossário aplica cada regra apenas ao texto original da tradução, inclusive ao reutilizar o cache (#456).
  Com `cat → dog` e `dog → cão`, `the cat and the dog` vira `the dog and the cão`, com uma aplicação
  de cada regra. O campo opcional `case_sensitive: true` distingue `US` de `us`; sem ele, o comportamento
  continua sem diferenciar caixa. Entradas que diferem só por maiúsculas/minúsculas são recusadas com
  `duplicate-case-term`, a menos que todas tenham `case_sensitive: true`: remova ou unifique as duplicatas.
  A etapa de pós-processamento sobe para versão 2, preservando as referências antigas de glossários e o
  reaproveitamento das traduções brutas no cache.

- Um crash durante a gravação do cache não o trava mais (#445). Um journal deixado por `kill -9` ou falta de energia
  fazia toda tradução seguinte recusar o cache como `cache_foreign`, sem saída. Agora a próxima tradução desfaz a
  gravação interrompida e reaproveita o cache. Um cache danificado de fato é informado como `cache_corrupt`, com o
  próximo passo certo, e não mais como arquivo estranho com conselho de verificar permissões.

- A tradução, o lote e a prévia recusam uma saída que aponta para o EPUB original antes de criar projeto ou consultar o tradutor, mesmo com `--overwrite`. Escolha outro caminho ou pasta. (#453)

- Uma tradução por IA (Claude, OpenAI, Ollama) não para mais o livro por causa de nomes e siglas (#465). Antes, o
  Ayvu escondia `NVIDIA`, `OpenAI`, `GPT` ou `SEO` atrás de marcadores; a IA não via o nome, errava a frase e não podia
  pôr o nome onde o português pede (`NVIDIA’s tools` é `as ferramentas da NVIDIA`), e a tradução certa era recusada.
  Agora a IA vê os nomes como estão e pode traduzir uma palavra de título em maiúsculas (`DATA` vira `DADOS`), que
  antes era tomada por sigla e tinha de voltar igual. Com IA, o Ayvu confere só o que nunca pode mudar: links,
  código, caminhos, comandos e a marcação do livro. Uma resposta que não dá para usar (marcador perdido,
  resposta vazia ou quebrada) faz o texto inteiro ser pedido de novo até 3 vezes; com IA, um texto nunca é mais
  traduzido aos pedaços, sem o resto da frase. Só se nenhuma resposta servir o livro para. Um sufixo colado a um
  termo ou à marcação (`SEO-optimized`, `<em>SEO</em>-optimized`) também não é mais tomado por opção de linha de
  comando, e duas marcações encostadas (comum em fórmulas vindas de PDF) não são mais contadas como um marcador a
  mais quando a tradução tira o espaço entre elas. Abreviações de letras soltas (`i.e.`, `e.g.`, `U.S.`) são texto
  comum, não identificadores de código. Com IA, uma resposta recusada na checagem final (um termo grudado na palavra
  seguinte) também faz o texto inteiro ser pedido de novo. O LibreTranslate continua como antes.

- Palavras ligadas por barra na prosa não são mais tratadas como caminho de arquivo (#464). `and/or`,
  `input/output`, `pros/cons` ou `true/false` eram protegidos e tinham de voltar iguais; com um tradutor de IA, a
  tradução correta (`e/ou`) era recusada e a tradução do livro inteiro parava. Agora duas ou três palavras só de letras
  ligadas por barra são texto comum; caminhos de verdade (`src/app.py`, `/usr/bin`, `./run.sh`, `exemplo.com/docs`)
  continuam protegidos. Também foi corrigido um termo que aparece sozinho e dentro de outro (`oreilly.com` e
  `http://oreilly.com` no mesmo parágrafo): o texto original não passava na própria checagem, e qualquer tradução,
  mesmo correta, era recusada. Como o que vai ao tradutor muda, a revisão da proteção sobe para 3: **traduções já
  guardadas no cache não são reaproveitadas** e são pedidas de novo (com provedores pagos, isso tem custo).

- Palavras comuns da prosa não ficam mais sem tradução (#444). `poetry`, `cargo`, `curl`, `node`, `$5` ou `#1`
  eram tomados por comandos e protegidos junto com o resto do parágrafo, que voltava em inglês; títulos em maiúsculas
  (`CHAPTER ONE`) também ficavam sem tradução. Agora um comando só é protegido no início da linha ou com argumento
  técnico, e termina no fim da frase. Como o que vai ao tradutor muda, a revisão da proteção sobe para 2: **traduções
  já guardadas no cache não são reaproveitadas** e são pedidas de novo (com provedores pagos, isso tem custo).

- Entidades HTML e `&` solto não somem mais do texto (#443). `&nbsp;`, `&mdash;`, `&copy;` (válidas em EPUB 2 com
  XHTML 1.1) e um `&` como em `AT&T` eram descartados pelo leitor XML: `one&nbsp;two&mdash;three` virava
  `onetwothree` no pedido ao tradutor, no cache e no livro traduzido. Agora o texto chega inteiro e o livro reconstruído
  traz os caracteres. Capítulos sem essas referências produzem exatamente os mesmos textos; nos afetados, os trechos
  corrigidos são traduzidos de novo ao retomar.

- O perfil `auto` carrega o modelo Ollama antes de medir (#433), com limite próprio de 120 segundos
  fora dos 20 segundos de medição. A carga conta nos 12 pedidos, não envia texto e mantém o padrão
  de `keep_alive` do Ollama. O plano informa a carga e distingue seu timeout de uma sonda lenta.

### Adicionado

- Perfil opt-in `--performance-profile auto` (#102): mede frases sintéticas em um tradutor local e escolhe
  configurações conservadoras, respeitando o teto do provedor e as opções explícitas. O plano mostra a
  escolha e o motivo; dry-run não envia nada. O tamanho de trecho continua o do `standard`, para que
  uma medição diferente não traduza o livro de novo. Provedores remotos/pagos, rede `none` e `cache-only` são
  recusados com orientação para usar `standard`. O benchmark não lê texto do livro, não grava traduções
  no cache nem cria proveniência; o padrão continua `standard`.

- Estilo de tradução escolhido pelo leitor, a partir de amostras conferidas do livro (#419): com um tradutor LLM
  (Ollama, Claude ou OpenAI), `ayvu perfil livro.epub --samples` mostra dois trechos do livro (um narrativo e um
  com diálogo, de 100 palavras ou mais; num livro curto, os mais longos, e o Ayvu avisa) traduzidos em três estilos:
  `fluente` (fluente e atual), `equilibrado` (o padrão) e `epoca` (fiel à época), com o perfil da obra aprovado,
  se houver. Toda versão passa pela revisão de IA feita pelo mesmo modelo: uma versão com erro de sentido
  (`mistranslation`, `omission`, `addition` ou `terminology`, `major` ou `critical`) é traduzida mais uma vez com o
  motivo do revisor e, se o erro continuar, não aparece; achados de estilo e fluência nunca escondem uma versão, e
  uma versão cuja revisão falhou aparece marcada como "não conferida". As amostras passam pela estimativa do
  `--dry-run`, pelo `--max-cost`, pelo consentimento remoto e pela política de rede, têm o seu próprio uso
  (`style_samples`), podem ser canceladas com Ctrl+C e nunca são salvas nem vão para o cache. `--style` e
  `--style-note` (uma nota do leitor, até 500 caracteres, enviada como dado) salvam a escolha no livro;
  `ayvu --style ... --style-note ... translate` muda o estilo só naquela execução, sem salvar. A ordem é: a opção
  da execução, a escolha do livro, e então `equilibrado`. No modo guiado, depois do perfil da obra, o Ayvu pergunta
  "Como você quer que este livro seja traduzido?", pode mostrar as amostras e aceita 1, 2, 3, uma nota ou os dois.
  O LibreTranslate não tem estilo: ele segue só o glossário, e o Ayvu avisa. A nota e as amostras são dados
  privados do livro; só o resumo (digest) da nota pode aparecer fora da pasta de processamento
  (`translation-styles/`).
- **Atenção ao cache:** o estilo faz parte do prompt de toda tradução LLM (uma nova revisão do prompt, v3), mesmo
  quando o leitor nunca escolhe, porque o padrão `equilibrado` também vai no pedido. Por isso as entradas de cache
  de traduções LLM feitas antes desta versão não são reaproveitadas: o livro é traduzido de novo (e pago de novo,
  num provedor remoto). Mudar o estilo ou a nota também traduz de novo; manter os dois reaproveita o cache. As
  traduções com LibreTranslate não mudam.
- Perfil da obra para tradução com LLM (#418): `ayvu perfil livro.epub --generate` faz o modelo do tradutor
  configurado (Ollama, Claude ou OpenAI) ler uma amostra do livro (o começo e trechos espalhados pelos capítulos,
  cerca de 6.000 tokens do texto visível, com título e autores) e escrever um rascunho curto: gênero, época e
  ambientação, narrador, registro, formas de tratamento, convenção de diálogo (`quotes` ou `em_dash`, uma escolha
  explícita), nomes recorrentes (manter ou traduzir) e notas. O perfil descreve o livro e nunca escolhe o estilo da
  tradução. `ayvu perfil livro.epub` mostra o perfil e o seu estado, `--edit` abre o rascunho no `$EDITOR` e o
  confere na volta (um campo fora do formato é recusado pelo nome e nada muda), `--approve` aprova e `--clear`
  remove. Só o perfil aprovado vai, como dado (`work_profile`), em todo pedido de tradução LLM daquele livro, com
  uma nova revisão do prompt; mudar o perfil traduz de novo. A geração passa pela política de rede, pelo
  consentimento remoto do projeto, pela estimativa do `--dry-run` e pelo `--max-cost`. O modo guiado oferece gerar o
  perfil antes da primeira tradução LLM de um livro sem perfil aprovado. O LibreTranslate não tem perfil: ele segue
  só o glossário, e o Ayvu avisa. O perfil fica na pasta de processamento (`work-profiles/`), é dado privado do
  livro e nunca vai para log, relatório ou proveniência.
- Recusa de livro com DRM explicada (#415): quando o EPUB tem texto cifrado pela loja, o Ayvu diz que o livro tem
  DRM, nomeia a proteção quando o arquivo a declara (Adobe ADEPT, Readium LCP ou Apple FairPlay), explica que não
  remove DRM e indica onde achar uma edição sem DRM (na loja ou na editora) ou uma fonte de domínio público, como
  o Project Gutenberg e o Standard Ebooks. O mesmo aviso vale para `translate`, `--preview`, `resume`, `extract` e
  `inspect`. A detecção só lê os arquivos de marcação do pacote: não há chave, decifragem nem licença. Um
  `encryption.xml` danificado continua com a mensagem própria, e livros sem proteção ou só com fontes ofuscadas
  não mudam.
- Tradução em lotes por capítulo com LLM (#410): com Ollama, Claude e OpenAI, os trechos de um capítulo vão
  em lotes de até 16 por pedido (menos quando passariam do orçamento de tokens do pedido), em vez de um trecho
  por pedido. A instrução vai uma vez por lote, o que barateia a tradução sem baixar a qualidade medida. Cada
  trecho continua com as mesmas conferências, glossário, proveniência, cache e registro de uso (com a sua parte
  dos tokens do lote); um trecho que o cache ou a memória já servem não entra no lote, e um pedido que o lote não
  tinha vai sozinho, como antes. A tradução em lote entra na identidade do cache (`batch_scope`), então ela e a
  de um trecho por pedido nunca servem uma à outra; o cache já existente de um trecho por pedido continua
  valendo. Há um ponto de cancelamento antes de cada lote, e uma queda no meio do capítulo perde no máximo um
  lote, que a retomada pede de novo. O teto de custo reserva o pior caso do lote inteiro, e o `--dry-run`
  estima os lotes. É o padrão; `ayvu --no-batch translate ...` (ou `resume`) e
  `translator_settings.<tradutor>.batch: "off"` no `config.json` voltam a um trecho por pedido. O LibreTranslate
  não muda. No relatório, "Provider calls" conta um por trecho enviado.
- Avaliação de provedores (#378): com `--batched` e `--judges`, as traduções feitas em lotes também são julgadas,
  como `<modelo> (per book)`, com nota MQM própria na seção "Per book". Cada trecho passa pelas mesmas conferências
  e pelo mesmo glossário do modo trecho a trecho, usando a resposta do lote; um pedido que o lote não tinha vai
  sozinho e é contado. O `--dry-run` inclui esse julgamento na estimativa.
- Avaliação de provedores, parte 2 (#378): a qualidade passa a ser medida por MQM. Cada tradução é revisada pela
  revisão por LLM do Ayvu (a da AI-10, com o mesmo prompt, esquema, consentimento, política de rede e teto de custo)
  feita por um modelo de outro provedor, `--judges anthropic:<modelo> openai:<modelo>`: o Claude avalia o GPT, o GPT
  avalia o Claude, e LibreTranslate e Ollama são avaliados pelos dois, com média. A juíza vê só o original e a
  tradução, nunca o modelo. A nota é a penalidade a cada 100 palavras (leve 1, grave 5, crítico 10), por modelo e
  por tipo de trecho, com os achados por categoria; a chrF++ fica como medida secundária. Cada juíza tem o próprio
  medidor e o próprio `--max-cost`. Depois da rodada, um formulário privado de revisão às cegas
  (`<relatório>-blind.csv`, 12 pares sorteados com semente, "A", "B" ou "tie") e a chave à parte; `--score-blind
  FORMULÁRIO.csv` conta as vitórias e a concordância entre você e a juíza (os dois arquivos ficam fora do git).
  Também: `--reuse RESULTADOS.json` reaproveita trechos já traduzidos com a mesma identidade, o mesmo prompt e o
  mesmo texto (o custo antigo aparece à parte); `--segments` e `--segment-timeout` para rodar só alguns trechos de
  um modelo local lento; `--batched` mede o corpus em lotes do núcleo de LLM ao lado do modo por trecho; uma
  contagem de marcas do português de Portugal por modelo; e seis parágrafos longos de domínio público no corpus
  (agora com 36 trechos). O `--dry-run` estima tradução, lotes e juízas e conta só o que seria enviado.
- Harness de avaliação de provedores em `benchmarks/` (#378), fora do pacote instalado e do CI com provedores
  reais: `uv run python benchmarks/run_eval.py --models PROVEDOR:MODELO ... (--dry-run | --fake | --real)`.
  O `--dry-run` estima chamadas, tokens e custo por modelo com o estimador do Ayvu e a tabela de preços datada,
  sem enviar nada; o `--fake` ensaia tudo com modelos falsos; o `--real` usa os adaptadores reais montados
  pela composição da CLI, com a política de rede e o consentimento de envio remoto (`--network-policy remote`
  e `--consent-remote PROVEDOR`), e o `--max-cost` limita cada modelo com o medidor do Ayvu, parando de forma
  limpa. O relatório (Markdown e JSON por segmento) registra a identidade do produtor como servida, a revisão
  do prompt, a decodificação, a versão da tabela de preços e o hash do corpus, e mede a checagem estrita do
  Ayvu, chrF++ (compatível com o sacrebleu, sem dependência nova), aderência ao glossário, latência p50/p95,
  tokens e custo. Corpus de 30 segmentos em inglês (domínio público e textos do projeto) com 10 referências
  em português do Brasil ainda em rascunho. O limite de tamanho (D10) passa a valer também para `benchmarks/`.
- Aceitar, editar ou rejeitar as sugestões da revisão por LLM e publicar o EPUB revisado (#385). Menu guiado novo,
  "7 Revisão" (todas as edições com `apply-review`, menos a Lite): revisar com IA (o revisor e o modelo são
  escolhidos a cada vez; o modelo do tradutor aparece como sugestão e nunca é trocado), revisar as sugestões uma a uma
  (aceitar, editar, rejeitar mantendo a tradução de máquina, pular ou sair; uma edição que quebra marcas ou partes
  protegidas é recusada na hora) ou em lote por achado e gravidade, com a contagem confirmada, e gerar o EPUB
  revisado. Comando novo `ayvu ai-review-accept PACOTE [--finding ...] [--severity ...] [--yes]`: conta as sugestões
  pendentes que casam, mostra a contagem e pede confirmação (`--yes` confirma sem perguntar); linhas já decididas
  nunca são tocadas e o conjunto confirmado não cresce. Cada decisão regrava o próprio pacote de forma atômica e a
  primeira guarda uma cópia `.bak`; parar e retomar é abrir o mesmo arquivo. Rejeitar uma sugestão mantém a
  tradução de máquina e marca a linha `reviewed` (o status `rejected` continua parando o pacote). O `apply-review`
  agora registra, por linha, `human_accepted_ai_suggestion` (o texto é exatamente a sugestão e a revisão por LLM do
  projeto registrou essa sugestão; o registro da IA vira pai e nomeia o revisor), `human_edit_validated` ou
  `human_kept_machine`; editar as colunas `ai_*` numa planilha não forja a origem. Nada é aplicado sem decisão. A
  memória de tradução aprovada com as sugestões aceitas fica para uma issue própria.
- Revisão da tradução por um LLM, `ayvu ai-review LIVRO PACOTE --reviewer <provedor>:<modelo>` (#384). O revisor
  (`ollama`, `anthropic` ou `openai`; o LibreTranslate não revisa) lê cada unidade com texto do pacote de revisão,
  menos as linhas já marcadas `reviewed`, e aponta um achado (`none`, `mistranslation`, `omission`, `addition`,
  `terminology`, `fluency` ou `style`), a gravidade e, quando tem, uma tradução corrigida. Tudo vai para um pacote
  novo, de versão 3, com cinco colunas a mais (`ai_finding`, `ai_severity`, `ai_suggestion`, `ai_reason` e
  `ai_suggestion_fingerprint`); `reviewed_text` continua com a tradução de máquina e `review_status` com `pending`.
  Nada é aplicado sozinho: o pacote de entrada, a tradução, o cache de tradução e o EPUB não mudam, e o
  `apply-review` aceita pacotes v2 e v3 sem aplicar nenhuma coluna `ai_*`. Uma sugestão que perde um marcador ou
  uma parte protegida é descartada com aviso, e o achado fica; uma recusa ou resposta inválida deixa a unidade sem
  achado, com o código do motivo. O revisor remoto usa a mesma política `remote` e o mesmo consentimento por
  projeto da tradução (o texto da ajuda de `--consent-remote` agora cita a revisão). As revisões ficam no cache,
  com identidade própria, e repetir não paga de novo. O uso do revisor vai para `provider_usage` com a coluna nova
  `operation` (`translation` ou `review`, migração 7 com backup) e um job próprio, e o `--max-cost` é um teto só da
  revisão: ao atingi-lo, nada é gravado. `--dry-run` estima tokens e custo sem requisições. O relatório, no
  terminal e em Markdown com `--report`, mostra os achados por categoria e gravidade e o uso do revisor. Guia:
  "AI review". O harness de avaliação fica para a AI-04 (#378) e o menu guiado para a AI-11 (#385).
- Tradução com OpenAI pela API Responses (#382). `--translator openai --network-policy remote`, com
  `OPENAI_API_KEY` no ambiente (a chave nunca é gravada nem impressa; `OPENAI_BASE_URL` e as variáveis de
  organização e projeto são ignoradas) e o modelo em `translator_models.openai`, sem modelo padrão. O texto do
  livro sai do computador só depois do seu consentimento; o único host é `api.openai.com`, sem SDK e sem proxy
  do ambiente. O Ayvu envia `store: false` e o cache de prompt em modo explícito sem ponto de corte, então nada
  fica guardado como estado da aplicação e nenhum trecho do livro é cacheado. No começo da execução real ele
  confere o modelo (`GET /v1/models/<id>`): modelo inexistente, chave recusada ou modelo já desligado
  (`shutdown_date`) param antes de qualquer texto. O esforço é `low` por padrão e muda em
  `translator_settings.openai.effort` (`low` a `max`); ele entra na identidade do cache. A tabela de preços
  (`2026-11-21`) passa a incluir sete modelos GPT-6; outros modelos usam `prices.openai.<modelo>` no
  `config.json`. Recusas e o filtro de conteúdo não são repetidos, cortes por tamanho são refeitos em pedaços
  menores, crédito esgotado ou teto de gasto param o job, e uma resposta de outro modelo (que não seja um
  snapshot datado do pedido) é rejeitada. O `--dry-run` segue sem requisições; só com consentimento já gravado,
  a chave e a política `remote` ele conta os tokens de entrada com o provedor. Um rótulo de modelo declarado
  agora pode ter ponto (`gpt-6.2-sol`). Cache de prompt e a Batches API ainda não existem. Guia: "Translating
  with OpenAI".
- Tradução com Claude pela API da Anthropic (#381). `--translator anthropic --network-policy remote`, com
  `ANTHROPIC_API_KEY` no ambiente (a chave nunca é gravada nem impressa) e o modelo em
  `translator_models.anthropic`, sem modelo padrão. O texto do livro sai do computador só depois do seu
  consentimento; o único host é `api.anthropic.com`, sem SDK e sem proxy do ambiente. No começo da execução
  real o Ayvu confere o modelo (`GET /v1/models/<id>`) e uma chave recusada ou um modelo inexistente param
  antes de qualquer texto. O esforço de raciocínio é `low` por padrão e muda em
  `translator_settings.anthropic.effort` (`low`, `medium`, `high`, `xhigh`, `max`); ele entra na identidade
  do cache. A tabela de preços (`2026-11-21`) passa a incluir `claude-opus-5-5`, `claude-sonnet-5-5` e
  `claude-haiku-5-5`; o `--max-cost` funciona com eles. Recusas não são repetidas, cortes por tamanho são
  refeitos em pedaços menores, o teto mensal de gasto para o job e uma resposta de outro modelo é rejeitada.
  O `--dry-run` segue sem requisições; só com consentimento já gravado do projeto, a chave e a política
  `remote` ele conta os tokens de entrada com o provedor. Cache de prompt, a Batches API e o fallback de
  recusa ainda não existem. Guia: "Translating with Claude".


### Alterado

- Uso, custo e teto de custo (#380). Cada requisição ao tradutor é contada uma vez só, mesmo com vários
  workers e retomadas, numa tabela nova do banco do projeto (`provider_usage`, esquema versão 6, com
  backup na migração): caracteres, palavras, tokens de entrada, saída e em cache e o custo em USD, sem
  nenhum texto do livro. Os relatórios do terminal e em Markdown ganham a seção "Usage" com chamadas,
  tokens, custo, custo por 1.000 palavras e a versão da tabela de preços; na retomada, também o total do
  job. LibreTranslate mostra caracteres, zero tokens e custo zero; Ollama mostra os tokens que informa, a
  custo zero. A tabela de preços é datada (`2026-11-20`) e pode ser sobrescrita em
  `prices.<tradutor>.<modelo>` no `config.json`, em dólares por milhão de tokens. A nova opção raiz
  `--max-cost <USD>` (`ayvu --max-cost 2.50 translate ...` ou `resume`) para antes da requisição que
  passaria do teto, contando o pior caso de cada chamada: o job termina como falho, não publica EPUB e
  pode ser retomado com um teto novo; um modelo sem preço conhecido é recusado com `--max-cost` antes de
  qualquer envio. O `--dry-run` com Ollama ou com provedor remoto passa a ser aceito: estima tokens e
  custo, rotulados como aproximados, e o pior caso, sem nenhuma requisição e sem consentimento.

- Saída HTTPS explícita e consentida para provedores remotos de IA (#379). A nova política
  `--network-policy remote` nunca é o padrão: mantém tudo o que `loopback` permite (LibreTranslate e
  Ollama seguem iguais) e acrescenta só HTTPS aos hosts que o adaptador do provedor declara, sem
  credenciais, query ou fragmento na URL, sem IP literal não declarado, ignorando sempre os proxies do
  ambiente e seguindo um redirecionamento só quando o destino também é declarado (a chave vai só ao host
  autorizado). Antes da primeira tradução remota de um projeto, o guiado e o modo comum explicam que o
  texto visível do livro e os termos do glossário saem da máquina (nomes de arquivos não) e perguntam uma
  vez; "não" sai com código 1 sem nenhuma requisição. O modo desenvolvedor exige `--consent-remote`. O
  consentimento fica no banco do projeto (provedor, hora UTC e versão do texto `remote-egress-v1`, esquema
  versão 5, com backup na migração) e sai com `ayvu consent revoke <epub|projeto>`. A credencial vem da
  variável de ambiente padrão do provedor, lida na hora, e nunca é gravada. Plano e relatórios mostram os
  hosts e a retenção declarada pelo provedor (`RETENTION_CLAIM`). Preview, dry-run e cache-only remotos
  ficam recusados. Nenhum provedor remoto real entra agora: Anthropic e OpenAI chegam depois.

- O runtime v1 não executa mais. Retomar um job v1 ou um checkpoint antigo (pelo `resume` ou pela oferta
  do guiado) é recusado com saída 1, com ou sem rótulo, antes de qualquer requisição, job ou arquivo, e os
  arquivos ficam intactos. A mensagem indica a versão congelada `v1-runtime-final` ou traduzir de novo;
  o guia "Upgrading from the v1 runtime" explica como terminar esses jobs nela.

- Seleção de tradutor e modelo na CLI, no guiado e em perfis: `translate --model` prioriza a flag,
  depois o perfil e `translator_models`. As Configurações oferecem descoberta de modelos Ollama,
  com entrada manual validada em caso de falha e cancelamento sem gravação. A retomada conserva o
  provedor e modelo originais pela proveniência, mesmo com a configuração alterada; pesos Ollama
  diferentes exigem restaurar o modelo ou iniciar outra tradução. Plano e relatórios exibem os nomes
  de provedor e modelo. LibreTranslate segue como padrão; as restrições de preview, dry-run e
  cache-only do Ollama permanecem.

- Antes de uma tradução nova (também em dry-run, cache-only e uma vez por lote), a CLI avisa quando o
  cache v1 tem textos do par de idiomas: eles ficam intactos e não são reaproveitados, e a tradução vai
  para o cache v2 ao lado. O arquivo v1 é lido só em modo somente leitura. A tabela da retomada mostra
  `Runtime: previous (v1)` para jobs v1. Guia novo: "Upgrading
  from the v1 runtime" (`docs/guide/upgrading-from-v1.md`).

- Toda tradução nova exige um rótulo de modelo declarado, inclusive lote, preview, dry-run e cache-only.
  Sem ele, a CLI encerra com saída 1 antes de rede, projeto, cache ou saída, indicando a opção 5 das
  Configurações ou `translator_models.libretranslate` no `config.json`. O guiado pede o rótulo no lugar,
  salva e segue; Enter cancela. Jobs v1 e checkpoints antigos continuam retomando no runtime original.

- Hooks de agentes versionados (`scripts/agent_hooks/ayvu_hook.py`, ligados em
  `.claude/settings.json`): bloqueiam merge com `--admin`, push forçado na `main` e alterações em
  livros, caches e dados privados; pedem confirmação antes de descartar trabalho local ou editar o
  v1; e avisam na hora quando um arquivo Python passa do limite de tamanho ou importa o v1 fora da
  composição.

- Skills de agentes versionadas em `.agents/skills/` (ligadas em `.claude/skills/`): as seis
  existentes atualizadas para a arquitetura atual e quatro novas (`ayvu-place-code`,
  `ayvu-add-provider`, `ayvu-validate` e `ayvu-ship-pr`).

- Regras para agentes de IA e contribuidores versionadas em inglês (`AGENTS.md`, com `CLAUDE.md`
  importando dele), template de PR em inglês e o portão rápido `scripts/check-fast.sh`
  (contratos de import, ratchet de tamanho, testes de arquitetura e `git diff --check`).

- Documentação: as páginas de `docs/guide/` foram traduzidas para inglês e reorganizadas por
  assunto (saída, relatório e extração foram para a página de tradução; o glossário ficou numa só
  página). Nenhum comportamento muda.

- Documentação: o README passa a ser curto e em inglês (o que é, início rápido, comandos e
  links). O conteúdo detalhado do README antigo foi para `docs/guide/`, uma página por assunto,
  com o índice em `docs/README.md`. A tradução dessas páginas para inglês vem em seguida.

- REF-18 (#286), passo 4: a retomada usa o runtime com que o job começou. Um job v1 termina no v1
  mesmo depois que um rótulo de modelo é declarado; antes, era recusado por incompatibilidade.

- #365: sem rótulo de modelo, `--cache-only` com mais de um worker (inclusive pelo perfil `high`)
  passa a ser recusado com uma mensagem clara, em vez de terminar com um erro técnico. Com rótulo,
  nada muda.

- REF-18 (#286), passo 3: a matriz de compatibilidade entre o v1 e o runtime rico fica registrada
  em `docs/architecture/decisions/v1-retirement-matrix.md`, com testes da tradução guiada com
  rótulo, do relatório Markdown e de um lote com falha. Nenhum comportamento muda.

- REF-18 (#286), passo 3: com rótulo, a falha do provedor para o livro sem EPUB parcial com ou sem
  `--fail-fast` e com qualquer número de workers; testes travam essa matriz e a retomada. A recusa
  interna de `--require-full-cache` sem `--cache-only` passa a usar a mensagem em português da CLI.

- REF-18 (#286), passo 3: com rótulo e `--translation-memory`, a CLI avisa que o cache v1 não é
  usado como memória e, quando `--tm-apply-threshold` é passado sem `--tm-conservative-auto-apply`,
  que a memória aproximada fica só como sugestão. A execução segue; sem rótulo, nada muda.

- REF-18 (#286), passo 3: as configurações do modo guiado ganham a opção 5 para declarar, trocar
  ou remover (com `-`) o rótulo de modelo `translator_models.libretranslate`, validado antes de
  salvar. Nada é inventado nem copiado do servidor; sem rótulo, tudo segue no runtime legado.

- REF-18 (#286), passo 2: tradução online rica com rótulo aceita `--workers N` e o perfil high
  sem reduzir N. Cada worker tem sessão, provedor e adaptadores próprios, com um único limitador
  de taxa por livro; um texto repetido entre documentos é traduzido uma só vez. Falha ou
  cancelamento param a admissão e esperam os workers iniciados; uma chamada HTTP em curso
  termina no seu timeout. Memória governada paralela continua recusada.

- REF-18 (#286), passo 2: cache-only rico durável aceita workers e perfil high sem
  reduzir N; documentos têm admissão limitada, consolidação em ordem e drain
  cooperativo sob o lease único, sem checkpoint novo. Conferências do cache
  preservam as travas SQLite de leitores concorrentes; workers online e memória
  governada paralela continuam recusados.

- REF-18 (#286), passo 2: preview raiz e guiado com rótulo usam a rota rica transitória,
  com provedor/discovery autorizados, limite padrão de 12 documentos, pasta Preview configurada,
  confirmação de overwrite e EPUB validado. Lê v2 somente com projeto correspondente existente
  e reaproveita bruto em memória antes do glossário, sem aquecer cache ou criar projeto/job,
  checkpoint, Markdown, revisão ou raw-results. Falha do provedor retorna 1 sem EPUB parcial
  nem alteração do destino. Sem rótulo, a saída e os efeitos v1 permanecem iguais.

- REF-18 (#286), passo 2: `translate --cache-only` com rótulo e worker único reconstrói pelo
  runtime rico durável, usando apenas cache exato v2 somente leitura, sem rede, provedor, TM,
  replay ou novos raw-results. Faltas preservam a fonte e geram o `.txt` existente;
  `--require-full-cache` bloqueia antes da reconstrução, preserva a saída anterior e retorna 1.
  Corrupção, excesso de candidatos e recusa de storage são fatais. Sem rótulo, o v1 permanece igual.

- REF-18 (#286), passo 2: `--dry-run` com rótulo de modelo usa execução rica transitória, sem rede,
  projeto/job ou escrita de cache. Lê somente o cache v2 autorizado por projeto existente; `--cache-only`
  preserva os originais ausentes e `--require-full-cache` avalia faltas. Workers configurados são mantidos,
  com análise local sequencial explícita. Sem rótulo, preview e cache-only fora de dry run seguem como antes.

- REF-18 (#286), extração R3: esquema SQL, codec JSON-v1 e administração legada por streaming
  passam de `v1/` para `knowledge/cache/`, com os imports e testes dedicados atualizados.
  O ciclo Knowledge/v1 desaparece; comportamento, mensagens, namespace e identidades são preservados.

### Adicionado

- AI-02 (#376): tradução com um modelo local servido pelo Ollama, pelo runtime rico. Basta nomear o
  modelo instalado em `translator_models.ollama` e usar `--translator ollama` (a `--url` padrão passa a
  ser `http://localhost:11434`). Antes de qualquer trabalho no livro, o Ayvu lista os modelos instalados
  e recusa com clareza um modelo ausente. O produtor fica `ollama` com o modelo `<nome>@<digest>`: pesos
  novos sob o mesmo nome não reaproveitam o cache antigo. Só HTTP de loopback, `--network-policy none`
  recusa antes de qualquer socket, e o padrão é um worker. `test-translator` e `languages` aceitam
  `--translator ollama`; a lista de idiomas do Ollama é declarada pelo Ayvu, porque um modelo não tem
  lista fixa. Dry run, preview e cache-only com Ollama ainda são recusados. Guia: "Translating with
  Ollama" (`docs/guide/ollama.md`).

- REF-18 (#286), passo 2: resolvedor local de planos por intenção e evidência canônica do cache v2,
  com identidade única, ambiguidade e falhas tipadas; ainda sem ligação à produção ou mudança na CLI.

- REF-18 (#286), passo 2: leitor interno somente leitura do cache v2, com consultas exatas e enumeração limitada de
  registros canônicos validados; ainda sem ligação à produção e sem efeito visível na CLI.

- REF-18 (#286): aposentadoria do v1 aceita pelo dono: retraduzir os dados antigos e guardar os
  originais v1 como histórico; exigir modelo declarado; manter preview, dry run e workers.

- REF-18 (#286): proposta de aposentadoria do v1 com inventário, lacunas do runtime rico,
  dependências e alternativas para caches e retomadas antigas; nada é removido nesta entrega.

- Retomada rica reaproveita resultados brutos (#242): uma continuação usa os documentos que
  o job anterior concluiu, sem chamar tradutor nem cache, quando as nove dimensões
  registradas são iguais. Mudança em uma delas refaz o documento e avisa qual foi
  (`raw_results_changed_<dimensão>`); dimensão não registrada impede o reuso sem ser
  chamada de mudança. O job anterior não é reaberto. Os resultados brutos passam à versão 2.

- Recuperação conservadora de memória governada no runtime rich/v2 por
  `--translation-memory` (#162), após o cache exato v2. Concordância e fuzzy têm
  limites de candidatos/bytes e decisões com proveniência. Fuzzy sugere por padrão;
  `--tm-conservative-auto-apply --tm-apply-threshold 0.98` autoriza a política
  conservadora. `--tm-legacy-cache-compatibility` habilita separadamente candidatos
  v2 de máquina, sempre não revisados; v1 sem estágio é excluído. Valores finais
  aprovados com pins compatíveis não recebem glossário novamente. O fluxo sem
  rótulo e o esquema/lifecycle governado existente permanecem; a migração 3 da
  memória acrescenta apenas índices de busca.

- Pipeline rico de produção opcional por `translator_models.libretranslate` no
  `config.json`, com modelo `declared:<rótulo>`, `DocumentTranslator` e cache exato
  em arquivo irmão `<--cache>.v2.sqlite` (#252). O v1 fica intacto, sem promoção de
  entradas. Trocar o modelo no servidor exige trocar o rótulo para evitar reutilização
  de resultados antigos. Sem rótulo, dry run e preview conservam seus fluxos anteriores.
- No runtime rico, falhas de provedor interrompem o livro sem publicar EPUB parcial,
  preservando segmentos no cache para `resume`. Retomadas entre `legacy/v1` e
  `rich/v2` são recusadas. Esta integração exige `--workers 1` e recusa
  cache-only (incluindo `--require-full-cache`) antes do provedor.

- `--network-policy none|loopback` por execução, incluindo menus, idiomas, teste,
  tradução/lote, preview e retomada. O padrão é HTTP loopback; `none` recusa antes
  de DNS, sockets, sessão e payload. A escolha não é persistida (#159).

- Contrato de perfis de tradução v1 por projeto, migração explícita dos perfis
  globais, revisões imutáveis e snapshots persistentes. A projeção separa efeitos
  no provedor bruto, pós-processamento, operação e metadados inertes para futuros
  consumidores. A CLI, o pedido LibreTranslate e o cache de produção continuam
  usando seus contratos atuais; `style` permanece informativo.

### Alterado

- REF-18 (#286), R1: relatório compartilhado movido para Translation e leitura dos fatos EPUB
  para Formats, preservando corpos, contadores e saídas dos dois runtimes.

- REF-18 (#286), R2: checkpoint compartilhado e leitura limitada passam do v1 para Recovery,
  preservando bytes, campos, defaults e retomadas dos dois runtimes; removidas as duas exceções de importação.

- REF-17 (#285), PR D: root desktop com edição explícita e superfície projetada antes dos recursos;
  testes auditam receitas atuais de provedores e formatos, preservando a CLI e o launcher stub.

- REF-17 (#285), PR C: CLI e menu montados pela superfície projetada, preservando comandos, opções e ajuda do `ayvu` instalado.

- Os adaptadores locais de revisão saem de `composition/builders/review_*.py` para `review/local_*.py`;
  o builder de revisão só os conecta (D5, decisão do dono de 2026-11-12).

- REF-17 (#285), PR B: manifestos imutáveis de cinco edições e projeção pura de comandos, menu e bindings, sem alterar a CLI instalada.

- REF-07 (#275): os casos de uso de inspeção e exportação do texto visível vão para
  `formats/use_cases.py` e são exportados por `ayvu.formats`; acaba o ciclo `content ↔ formats`.

- REF-20 (#288), lote D: índice `docs/architecture/README.md`; a matriz de casos de uso vira o contrato
  `modules/interfaces-cli.md` e o snapshot `cross-cutting/cli-surface.md`; a verificação de dependências e o baseline
  da refatoração vão para `cross-cutting/`. `docs/architecture/` passa a ter só `decisions/`, `modules/` e
  `cross-cutting/`, todos os documentos em inglês, com até 400 linhas e links verificados.

- REF-20 (#288), lote C6: as decisões de fronteiras do monólito modular e do modelo de ameaças ficam em
  `decisions/`, e seus contratos vão para `cross-cutting/` (fronteiras, donos dos módulos, modelo de ameaças e
  registro de ameaças), junto com a política de rede e o guia de onde vai o código novo.

- REF-20 (#288), lote C5: os ADRs de desktop, worker local e secret store vão para `decisions/`; o mapa de
  arquivos da decisão de estrutura de pacotes vai para `cross-cutting/refactoring-map.md`; as decisões de assistência
  e de direitos são divididas por assunto em registros companheiros com o mesmo cabeçalho, todos com até 400 linhas.

- REF-20 (#288), lote C4: registro do pipeline separado dos contratos de tradução,
  projeto e contexto por módulo, com links e leitores preservados.

- REF-20 (#288), lote C3: registros de conteúdo, formatos e providers separados dos contratos
  por módulo, com tabela de compatibilidade, links e leitores preservados.

- REF-20 (#288), lote C2: registros de projetos, jobs e proveniência separados dos contratos
  operacionais por módulo, com links e leitores preservados.

- REF-20 (#288), lote C1: contratos de preferências, conhecimento, biblioteca, revisão e perfis
  de projeto reunidos por módulo, com leitores e caminhos atualizados.

- REF-20 (#288), lote B2: propostas de assistência e governança de direitos/finalidades traduzidas
  para inglês, com leitor documental ajustado; regras e estado Proposed preservados, sem mover ou dividir.

- REF-20 (#288), lote B1: 16 documentos de módulos e fronteiras traduzidos para inglês, com links e
  leitor documental ajustados; decisões, contratos e exemplos preservados, sem mover ou fundir arquivos.

- REF-20 (#288), lote A: cabeçalhos das 21 decisões de arquitetura padronizados, com teste de formato e
  inventário; estados, datas e registros de aceite preservados, sem mover ou dividir documentos.

- REF-19 (#287): `docs/architecture/where-code-goes.md`, o guia de onde vai o código novo, com a tabela por
  módulo e o checklist de PR, e `scripts/arch_metrics.py` no checklist de release.

- REF-16 (#284): `check_tree`, o verificador do teste de fronteiras antigo, sai de 119 linhas para um
  coordenador de 15 que chama seis passos na mesma ordem. Com isso o ratchet não lista mais nenhum teste.

- REF-16 (#284), lote L: os testes de arquitetura, documentação e decisões vão para `tests/architecture/`, os das
  etapas de CI para `tests/ci/`, o empacotamento do desktop para `tests/interfaces/desktop/` e as pesquisas para
  `tests/research/`. Nenhum arquivo de teste fica acima de 400 linhas, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K6: os testes de `TranslateProject` saem de um arquivo de 1.250 linhas para oito em
  `tests/translation/` (gates do plano, destino, cancelamento, reconciliação, renovação do lease, portas,
  diagnósticos e continuação), preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K5: testes do preflight movidos para `tests/translation/`, divididos entre recursos locais e
  rotas do provedor, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K4: testes de recuperação movidos para `tests/recovery/` (e a escolha do estágio de retomada para
  `tests/translation/`), divididos pelo código que cobrem, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K3: testes de documentos e cache exato divididos
  por responsabilidade, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K2: testes de contexto e recuperação de memória divididos
  por responsabilidade, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote K1: testes de lote e contratos de tradução movidos
  para `tests/translation/`, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote J5: testes de workflow e integração de lote divididos
  por responsabilidade, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote J4: testes de CLI rica, composição e rótulos de modelo
  divididos por responsabilidade, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote J3: testes do comando de projeto da CLI divididos em sete
  arquivos por responsabilidade, preservando os mesmos testes e invariantes core.

- REF-16 (#284), lote J2: arquivo-base de testes da CLI dividido por responsabilidade,
  com valores no kernel e preservação dos 43 testes e invariantes core.

- REF-16 (#284), lote J1: cinco módulos restantes de testes da CLI movidos para
  `tests/interfaces/cli/`, preservando os 57 testes e a seleção core.

- REF-16 (#284), lote I: testes da tradução legada movidos para seus pacotes,
  com divisões por responsabilidade e preservação dos testes e invariantes core.

- REF-16 (#284), lote H: testes de conteúdo e formatos movidos para seus pacotes,
  com divisões por responsabilidade e preservação dos testes e invariantes core.

- REF-16 (#284), lote G2: testes de revisão movidos para `tests/review/`,
  com divisões de codec, mapeamento e aplicação e preservação dos testes.

- REF-16 (#284), lote G: testes de glossário e memória movidos para seus pacotes,
  com divisões por contrato e preservação dos testes e invariantes core.

- REF-16 (#284), lote F: testes de cache movidos para seus pacotes,
  com divisões por contrato e preservação dos testes e invariantes core.

- REF-16 (#284), lote E: testes de jobs, artefatos e proveniência movidos para seus pacotes,
  com divisões por contrato e preservação dos testes e invariantes core.

- REF-16 (#284), lote D: testes de projetos e biblioteca movidos para seus pacotes,
  com divisões de store e perfis e preservação dos testes e invariantes core.

- REF-16 (#284), lote C: testes de provedores e rede movidos para seus pacotes,
  com divisões por contrato e preservação dos testes e invariantes core.

- REF-16 (#284), lote B: testes de kernel e preferências movidos para seus pacotes,
  com migrações SQLite divididas por transações e publicação, preservando os testes.

- REF-16 (#284), lote A: suporte de testes extraído para pacotes regulares, com
  imports absolutos e os mesmos testes e invariantes core.

- Licença: o Ayvu deixa de ser MIT e passa a ser proprietário, com todos os direitos
  reservados a S.Ralt. Versões até o commit `975dbe7` continuam MIT para quem as
  recebeu. O pacote é marcado para não ser enviado ao PyPI por engano.

- O transporte LibreTranslate fixa os sockaddrs loopback validados, ignora
  proxies/credenciais ambientes e `.netrc` e recusa todo redirect. URLs remotas,
  HTTPS, authorities ambíguas e credenciais na URL agora retornam recusa tipada,
  sem migração ou fallback. Erros HTTP/conexão omitem URL e corpo de resposta.
  A biblioteca avisa que o leitor externo fica fora da garantia offline (#159).

- O cache standalone dispõe de preparação e repositório exato v2 para o caminho
  rico. A migração preserva as entradas v1 sem promovê-las a acertos v2. A CLI
  administra namespaces explícitos e oferece importação v2 com mapa externo e
  previsão; os comandos legados continuam disponíveis. Representações dos DTOs
  legados de cache ocultam texto e caminho.
- O catálogo guiado de glossários recusa links simbólicos e arquivos com múltiplos
  links físicos, sinaliza arquivos inválidos ou grandes demais e limita arquivos,
  entradas e texto. Salvar é atômico, e uma edição é recusada se o arquivo mudou
  depois de aberto. Caminhos explícitos `--glossary` mantêm o carregador avançado
  existente.

- O comando `translate` aceita no máximo 100 EPUBs e recusa `--missing-output`
  com múltiplos arquivos; em cache-only, o nome dos textos ausentes continua
  automático por livro. Destinos duplicados são recusados antes do lote, e as
  decisões de conflito do modo comum são coletadas antes do primeiro item.
  A exaustão dos nomes automáticos falha apenas o item. Uma interrupção retorna
  os resultados dos itens iniciados e não inicia o próximo; uma recusa anterior
  à execução não exibe resumo vazio. Falha ao salvar o relatório falha o item,
  preservando a informação de EPUB já publicado. Ainda há uma janela entre a
  última verificação e a substituição ou criação exclusiva do arquivo.
- A abertura de um EPUB da biblioteca revalida o arquivo antes de iniciar o leitor; um arquivo
  substituído pede para abrir a biblioteca de novo. Itens ignorados, como pasta sem permissão ou
  link para fora da pasta de livros, geram um aviso em vez de sumir em silêncio.
  Interpretadores de comandos como `sh` não são aceitos em `Reader app`.
- Inspecionar ou exportar cache ausente não cria o banco nem sua pasta; a
  exportação continua produzindo JSON vazio. A limpeza verifica se a seleção
  mudou antes de remover entradas e erros detalhados usam códigos sem conteúdo.
  A exportação recusa substituir o próprio arquivo SQLite do cache.
  Exportação e importação têm limite de 512 MiB e 1.000.000 de entradas; acima
  disso, exporte em partes com `--source`, `--target` ou `--before`.

### Adicionado

- Extra opcional `desktop` com PySide6-Essentials e ponto de entrada reservado
  `ayvu-desktop`; a interface será implementada em DESKTOP-010. A instalação
  da CLI continua independente do Qt.

- Modo comum guiado ao executar `uv run ayvu`.
- Modo desenvolvedor direto e opcao global `--mode`.
- Preview traduzido com `uv run ayvu --preview livro.epub`.
- Comando `languages` para listar idiomas retornados pelo LibreTranslate.
- Selecao guiada de idioma de destino no modo comum, usando o idioma padrao
  salvo ou a lista retornada pelo LibreTranslate.
- Configuracao local em JSON com idioma padrao, pasta base dos livros, nomes
  das pastas das funcionalidades e app leitor de EPUB.
- Fluxo de primeiro uso para escolher idioma padrao, pasta base e nomes de
  pastas antes de salvar a configuracao.
- Menu `Settings` para alterar idioma padrao, pasta base, nomes de pastas e app
  leitor.
- Biblioteca inicial para listar EPUBs originais e traduzidos e abrir o arquivo
  escolhido no leitor configurado ou detectado pelo sistema.
- Deteccao automatica do idioma de origem pelo metadado do EPUB quando
  `--source` nao e informado.
- Plano de traducao exibindo origem e destino antes de iniciar.
- Validacao de rota de traducao pelo LibreTranslate, com suporte a rota
  intermediaria via ingles quando nao houver rota direta.
- Preflight antes da traducao real, verificando EPUB, cache, glossario, idiomas,
  rota de traducao e tradutor.
- Comandos `cache inspect`, `cache clean`, `cache export` e `cache import` para
  gerenciar o cache SQLite fora do fluxo normal de traducao.
- Memoria de traducao opcional (`--translation-memory`) que reaproveita trechos
  parecidos por similaridade, com aplicacao acima de `--tm-apply-threshold` e
  sugestao de revisao entre `--tm-suggest-threshold` e `--tm-apply-threshold`.
- Controles de execucao do tradutor com `--requests-per-second`,
  `--retry-backoff` e `--retry-backoff-max`, incluindo retry de HTTP `429` e
  HTTP `5xx` com backoff exponencial.
- Opcao `--workers` no comando `translate` para processar documentos internos do
  EPUB em paralelo, mantendo `1` como padrao conservador, conexoes SQLite e
  sessoes HTTP separadas por worker e montagem final em ordem deterministica.
- Plano, progresso, interrupcao e retomada agora mostram os controles de
  execucao usados (`Workers`, `Rate limit` e `Retry policy`), incluindo a ordem
  deterministica do progresso quando `--workers` e maior que `1`.
- Perfis de performance com `--performance-profile low|standard|high|custom`,
  aplicando presets para workers, limite de requisicoes, chunking e politica de
  retry, com flags explicitas tendo precedencia.
- Estado local de retomada em `~/Documentos/Livros/Processando` ou na pasta de
  processamento configurada.
- Checkpoints de progresso no estado de retomada, atualizados a cada capitulo com
  total de capitulos, capitulo atual, capitulos concluidos, capitulos com falha e
  contagem de segmentos que falharam.
- Comando `resume` para retomar uma traducao em andamento a partir do checkpoint
  salvo, reaproveitando as opcoes da execucao e o cache.
- Oferta de retomada no modo comum quando uma traducao em andamento e detectada.
- Relatorio Markdown opcional no modo comum.
- Validacao do EPUB gerado com barra de progresso, avisos de capitulos vazios,
  links internos quebrados e imagens referenciadas ausentes.
- Tutorial para modo comum, fluxo intermediario e modo desenvolvedor.
- Testes com EPUB minimo gerado por codigo.
- GitHub Actions para rodar `uv run pytest`.
- Documento de fluxo de issues, branches, pull requests e releases.
- Arquivos iniciais de manutencao do projeto: `LICENSE`, `CHANGELOG.md` e
  `CONTRIBUTING.md`.
- Glossario avancado com regras `translate`, `preserve` e `forbidden`,
  mantendo compatibilidade com o formato simples de pares de termos.
- Relatorio de uso do glossario com contagem de termos aplicados, termos
  obrigatorios ausentes e termos proibidos encontrados na saida.
- Menu guiado de glossarios no modo comum, com criacao, edicao, previa,
  validacao, salvamento local e selecao antes de traduzir.
- Perfis de traducao em `config.json`, com selecao por `--profile`, idioma de
  destino padrao, glossario associado e campo de estilo informativo.
- Opcao `--translate-metadata` para traduzir o titulo do EPUB e a navegacao
  EPUB 3 de forma explicita e conservadora.
- Opcao `--translate-alt-text` para traduzir o texto alternativo (`alt`) das
  imagens, preservando a imagem e demais atributos e contando os textos no
  relatorio. Leitura de texto dentro da imagem (OCR) fica fora do escopo.
- Opcao `--review-output` para exportar um pacote v2 vinculado ao projeto,
  à fonte, ao artefato traduzido e às unidades estáveis.
- Comando `apply-review` com validação opcional `--validate-only` e publicação
  reconciliável de um novo EPUB revisado, preservando a fonte e a tradução
  automática.
- Traducao em batch no comando `translate`, aceitando multiplos EPUBs,
  `--output-dir`, relatorios Markdown por livro e `--continue-on-error` para
  seguir processando apos falhas.
- Opcao `--chapters` no comando `translate` para traduzir apenas capitulos
  selecionados por indice, faixa ou padrao, preservando os demais capitulos sem
  mudancas.

### Atualizado

- `inspect` e `extract` agora usam os casos de uso compartilhados de inspeção e
  exportação de texto visível pelo registry de formatos. A tabela, os nomes e o
  Markdown continuam iguais; a inspeção é somente de leitura. `extract` valida
  todos os destinos antes de escrever e publica cada arquivo atomicamente,
  preservando arquivos sem relação. Se uma falha ocorrer após uma publicação, a
  saída informa o número concluído e o restante. No modo desenvolvedor, o detalhe
  que antes mostrava a exceção do parser agora mostra um código de motivo
  normalizado, sem conteúdo do livro ou caminhos originados pelo parser.
  `inspect` de livro protegido por DRM mostra só um aviso, sem os dados do livro, e
  `extract` o recusa, como `translate` já fazia. Em `extract`, caracteres de nome de
  capítulo inválidos em algum sistema (`c:h`, `c*h`) viram `_`, e nomes longos demais
  são encurtados, para o texto de todo capítulo ser exportado. Pasta de saída
  inválida gera mensagem própria em vez de falha não tratada.
- `apply-review` aplica só as linhas marcadas como `reviewed`; as demais mantêm a
  tradução automática e não são registradas como revisão humana. Editar uma linha sem
  marcá-la, ou marcar uma como `rejected`, recusa o pacote.
- O contrato de revisão ganhou o pacote v2 `ayvu.review_exchange`, limitado e
  ligado a projeto, fonte, artefato de tradução, formato, locator e unidades
  estáveis. CSV v1 agora é apenas para inspeção: `apply-review` recusa antes de
  abrir o EPUB ou criar saída e informa `legacy_reexport_required`. O caso de uso
  de aplicação agora exporta pacotes v2 de `TranslateProject`, valida sem efeitos
  colaterais e aplica pelo protocolo de publicação/reconciliação D106. `apply-review`
  aceita `--validate-only`; v1 continua exigindo reexportação. Veja
  `docs/architecture/modules/review.md` e `docs/architecture/modules/review.md`.
- `translate`, a tradução guiada e cada livro de um lote agora rodam pelo caso de
  uso `TranslateProject`, como um job durável com um único resultado final. Prompts,
  relatórios, nomes de saída e códigos de saída não mudam, salvo o que está abaixo.
  Dry-run e preview continuam sem projeto. Veja
  `docs/architecture/modules/translation-project.md`.
- `resume` e a oferta do modo guiado agora retomam pelo job da tradução interrompida,
  com um novo job ligado a ele, sempre que o arquivo de estado corresponde a esse job.
  Os prompts não mudam. Um arquivo antigo sem job correspondente segue pelo caminho
  anterior. Passam a ser recusados: retomar uma tradução ainda viva em outro processo, e
  um livro alterado que um projeto registrou. Antes, ambos rodavam em silêncio. Um arquivo
  de estado que não é UTF-8 deixa de causar traceback. A retomada continua sendo uma
  reexecução completa sobre o cache, sem reaproveitar etapas. Veja
  `docs/architecture/modules/recovery.md`.
- Passam a ser recusados, com mensagem clara e em todos os modos, EPUBs com conteúdo
  protegido, nomes internos inseguros, arquivos internos repetidos, entidades XML ou
  além dos limites de tamanho e compressão. Antes eles eram traduzidos.
- `mimetype` defeituoso agora é corrigido na saída.
- `--fail-fast` agora termina com uma mensagem, e não com um traceback.
- A saída não aparece mais durante a escrita: ela é publicada de uma vez no fim, e a
  validação roda antes disso. Um `--overwrite` só troca o arquivo antigo no fim.
- Um computador suspenso por mais de uma hora faz a tradução terminar com falha, sem
  publicar nada. O que foi traduzido fica no cache.
- A mesma tradução em dois processos ao mesmo tempo é recusada.

- Traducao de HTML agora ocorre por bloco (paragrafos, titulos e itens de
  lista), substituindo tags internas como `em`, `strong` e links por
  placeholders e restaurando-as depois. O cache passa a usar o bloco como
  unidade de traducao.
- Saida padrao da traducao no modo comum agora e confirmada antes de iniciar.
- Modo comum permite sobrescrever, escolher outro nome ou cancelar quando o EPUB
  de saida ja existe.
- Erros esperados mostram mensagens mais curtas no modo comum e detalhes
  tecnicos no modo desenvolvedor.
- Avisos da validacao final entram no relatorio do terminal e no relatorio
  Markdown.
- README e relatorio tecnico foram atualizados para refletir modos de uso,
  retomada, configuracao, biblioteca, validacao, CI e roadmap.
- `glossary.example.json` agora demonstra o formato avancado de glossario.
- Documentada a decisao de manter um glossario ativo por traducao ou perfil,
  adiando empilhamento generico e preferindo uma futura evolucao por glossarios
  com regra padrao de arquivo.

### Corrigido

- A abertura de projetos já atualizados deixa de varrer o banco inteiro a cada repositório (#432).
  Identidade, versão e histórico de migrações continuam conferidos; uma abertura comum já não comprova
  a integridade de todas as páginas. Corrupção encontrada no uso gera erro de armazenamento tipado, e
  antes de criar um job a tradução termina como projeto indisponível. Atualizações mantêm a varredura
  antes de qualquer backup ou escrita e recebem prazo proporcional ao tamanho, limitado a 30 segundos.
  A memória aprovada compartilha essa melhoria; o cache de traduções mantém suas verificações próprias.

- A abertura do projeto agora distingue outro comando usando o banco (`busy`) de um disco que excedeu
  o prazo (`deadline`), com orientação para esperar ou repetir, sem sugerir corrigir permissões (#431).

- Ctrl+C com dois ou mais workers não espera mais os capítulos já começados terminarem (#335). Antes, cada worker
  traduzia o capítulo inteiro depois do Ctrl+C (num capítulo de 20 parágrafos, 17 pedidos a mais) e ainda repetia um
  pedido que falhava (com timeout de 30 s e 2 novas tentativas, 91 s de espera). Agora o Ctrl+C pede o cancelamento na
  hora: o pedido em andamento termina dentro do seu timeout, nenhum trecho novo nem nova tentativa é enviado, e a
  tradução pode ser retomada. O trecho que estava em andamento é pedido de novo na retomada; com um LLM em lotes, é o
  lote daquele capítulo. Com um worker, nada muda.
- Ctrl+C com dois ou mais workers não fica mais, raramente, sem efeito até o capítulo em andamento terminar. Isso
  acontecia quando o Ctrl+C chegava no instante em que o Ayvu começava a esperar um capítulo; agora ele é percebido
  em até 0,1 s.
- `cache export` e `cache import` não escondem mais uma falha do disco ao criar o arquivo temporário (#333). Se o
  arquivo recém-criado não podia ser identificado, o Ayvu mostrava um erro interno, deixava o descritor aberto e um
  `.ayvu-cache-export-*` ou `.ayvu-cache-import-*` esquecido na pasta. Agora o erro é o de disco (`file_error` ou
  `disk_full`), o descritor é fechado e o arquivo é apagado, só se ainda for o arquivo vazio que o Ayvu criou. A
  cópia de segurança do `export --overwrite` também não fecha mais o mesmo descritor duas vezes quando falha.
- A revisão por LLM com um modelo da Anthropic não falha mais em todo trecho (#408). A API recusava o esquema da
  resposta (`severity` com um `enum` dentro de uma lista de tipos), e cada revisão terminava em `provider_rejected`;
  agora esse campo vai como `anyOf`. A OpenAI recebe o mesmo esquema de antes, e a tradução não muda.

- A conferência das partes protegidas não recusa mais uma tradução correta quando a palavra colada a um marcador
  interno muda na tradução (#404). Texto em itálico, negrito ou link traduzido por Claude, GPT ou Ollama era recusado
  (`placeholder_mismatch`), e o do LibreTranslate caía no caminho de recuperação. Marcadores reescritos, extras,
  perdidos ou fora de ordem continuam recusados.

- REF-18 (#286): retomar uma tradução rica com mais de um worker falhava com
  `'WorkerProvenance' object has no attribute 'list_by_artifact'`; a proveniência de cada worker
  agora também lê, e os documentos completos são reaproveitados.
- REF-18 (#286): com vários workers, o erro de quem produzia um texto repetido, ou uma parada
  observada durante a espera, aparecia como `cache_repository_failed`; agora a causa original é mantida.

- Glossários gerenciados: duas criações simultâneas do mesmo nome em grafias
  diferentes (por exemplo `Café.json` e `CAFE` com acento combinante) podiam ambas
  vencer em overlayfs, usado pelo Docker, porque a listagem usava um descritor aberto
  antes da trava. A listagem agora usa um descritor aberto sob a trava. Achado pela
  etapa Docker da #261.
- `--overwrite` com a saída igual ao original agora é recusado antes de qualquer
  escrita. Antes o comando terminava com `BadZipFile`.

- `--translate-metadata` e a aplicacao de uma revisao mudam so o texto do titulo no OPF.
  Atributos como `opf:role`, declaracoes de namespace, comentarios e CDATA nao se perdem
  mais, e o OPF fica identico byte a byte quando o titulo nao muda.
- Um titulo com comentario, elemento ou entidade dentro fica sem traducao e aparece como erro
  no relatorio, em vez de ser traduzido em parte.
- Uma traducao de titulo com caractere invalido em XML nao gera mais um OPF invalido: na
  traducao ela vira erro no relatorio, e ao aplicar uma revisao o comando falha sem gerar saida.
- Atributos com prefixo em tags inline, como `epub:type` e `xlink:href`, nao perdem mais
  o prefixo no EPUB traduzido.
- Comentarios e instrucoes de processamento dentro de tags inline nao viram mais texto
  visivel ao leitor.
- Texto do livro parecido com um marcador interno (`__AYVU_TAG_0__`) nao e mais trocado por
  marcacao.
- Interrupcao com `Ctrl+C` mostra progresso parcial e orienta reutilizar o
  cache.
- EPUB invalido em `inspect` e `extract` falha sem traceback.
- Texto duplicado no README foi removido.

### Interno

- Gate de testes core (#282): os testes de CLI que a REF-14 leva para `tests/interfaces/cli/` voltam a ser
  `core`, então as pull requests os rodam como rodavam dentro de `test_cli.py`.
- CLI dividido por grupo de comandos (REF-14, #282, primeira parte): a saída Rich compartilhada vai para
  `interfaces/cli/render.py`, os padrões e a política de rede da execução para `options.py`, e os
  comandos `inspect`/`extract` e `languages`/`test-translator` para `commands/content.py` e
  `commands/translator.py`. O `app.py` registra os comandos na mesma ordem de antes, então a ajuda não
  muda. Os testes desses comandos saem de `test_cli.py` para `tests/interfaces/cli/`.
- CLI dividido, segunda parte (REF-14, #282): os comandos `cache` (inspect, clean, export e import) e os
  auxiliares que só eles usam vão para `commands/cache.py`, e seus testes para `tests/interfaces/cli/`.
- CLI dividido, terceira parte (REF-14, #282): `apply-review` vai para `commands/review.py`, e a leitura
  da configuração salva e da pasta de processamento vai para `interfaces/cli/settings.py`. Todo o CLI
  passa a buscar a pasta de processamento em `settings._processing_dir`, num só lugar, e os testes
  substituem esse ponto, em vez de uma cópia por módulo.
- CLI dividido, quarta parte (REF-14, #282): o relatório da tradução vai para `interfaces/cli/report.py`,
  e o local do livro de saída e a decisão sobre arquivo existente vão para `interfaces/cli/output.py`.
- CLI dividido, quinta parte (REF-14, #282): o plano e as opções da tradução, a execução de um livro, o
  lote e o preview saem de `app.py` para módulos próprios (`plan`, `translate_options`, `run`,
  `run_messages`, `run_support`, `batch` e `preview`).
- CLI dividido, sexta parte (REF-14, #282): os comandos `translate` e `resume` vão para
  `interfaces/cli/commands`, com a retomada que o fluxo guiado também usa.
- CLI dividido, última parte (REF-14, #282): o fluxo guiado vai para `interfaces/cli/guided`, um módulo
  por tela. O `app.py` fica só com os apps Typer, o callback `main` e o registro dos comandos.
- `review/exchange.py` dividido (REF-15, #283, primeira família): o modelo do pacote, os marcadores, o
  codec CSV, a conferência com o contexto atual e a leitura e escrita em disco viram módulos próprios. A
  API de `ayvu.review` e os bytes do pacote não mudam.
- `knowledge/cache/identity.py` dividido (REF-15, #283, segunda família): valores, escopos, entradas,
  resolução cache-only e memória compatível viram módulos próprios. A projeção e o decoder ficam em
  `identity.py`; a API de `ayvu.knowledge.cache` e as identidades persistidas não mudam.
- `translation/project.py` dividido (REF-15, #283, terceira família): contratos, renovação do lease e
  execução ativa viram módulos próprios. Admissão e reconciliação ficam em `project.py`; a API de
  `ayvu.translation` e o fingerprint do plano não mudam.
- `translation/document.py` dividido (REF-15, #283, quarta família): contratos, resultados brutos,
  replay, proveniência e bindings viram módulos próprios. O tradutor e o estado da execução ficam em
  `document.py`; a API de `ayvu.translation` e os bytes persistidos não mudam.
- `knowledge/cache/admin_v2_store.py` dividido (REF-15, #283, quinta família): consultas SQLite,
  arquivos, exportação, registros e importação passam a módulos próprios; os três coordenadores
  longos delegam passos contíguos, preservando formatos, checkpoints e transações.
- `composition/builders/review.py` dividido (REF-15, #283, sexta família): arquivos, contexto,
  pacotes, início e operações passam a módulos irmãos; os dois coordenadores longos delegam
  passos contíguos, preservando validação, publicação, jobs e proveniência.
- Interfaces em `ayvu.interfaces` (REF-13, #281): o CLI vai para `interfaces.cli` (`app`, `progress`,
  `contracts`) e o desktop para `interfaces.desktop`, com `bootstrap` como entrada. Os comandos `ayvu` e
  `ayvu-desktop` continuam os mesmos e passam a apontar para `ayvu.interfaces.cli.app:app` e
  `ayvu.interfaces.desktop.bootstrap:main`. Com isso termina a sequência de movimentações:
  só `content_use_cases` continua solto na raiz, à espera da decisão sobre onde ele mora.
- Revisão em `ayvu.review` (REF-12, #280): `review.application`, `review.exchange`,
  `review.csv_export` e `review.csv_import`. Review ganha uma camada própria acima de translation,
  porque aplica revisões sobre o resultado da tradução e translation nunca importa review. Somem a
  última exceção entre módulos da mesma camada e os dois contratos que ela pedia.
- Providers e tradução em pacotes (REF-11, #279): `ayvu.providers` (`ports`, `capabilities`, `discovery`,
  `service`, `network`, `session` e `libretranslate`) e `ayvu.translation` (`plan`, `pipeline`, `engine`,
  `document`, `chunking`, `preflight`, `resume_reuse`, `project`, `batch`, `batch_output` e `context`).
  O cliente HTTP do LibreTranslate sai do v1 para `providers.libretranslate.client`, porque o adaptador
  rico também o usa. A porta dos provedores fica em `providers.ports`, já que translation importa
  providers. O preflight recebe a checagem do cache v1 da composição. Some `translation ↔ v1`.
- Formatos em `ayvu.formats` (REF-10, #278): `formats.contracts`, `formats.service`, `formats.local`,
  `formats.epub` (`archive`, `adapter`, `io`, `html_structure`, `validation`) e
  `formats.markdown.writer`. O `epub_io.py` foi dividido: a leitura do EPUB fica em `formats.epub.io`,
  e a tradução v1 do livro inteiro, com o CSV de revisão, vai para `v1/epub.py`, porque só o v1 a usa.
  Formats não importa mais review nem v1, e somem `formats ↔ review` e `formats ↔ v1`.
- Conhecimento em `ayvu.knowledge` (REF-09, #277): `knowledge.cache` (identidade, esquema,
  repositório, intercâmbio e administração), `knowledge.memory` (`fuzzy` e o subpacote `approved`) e
  `knowledge.glossary` (regras e catálogo). `memory_retrieval` vira `translation.stages`, porque é um
  estágio do pipeline. A memória de tradução passa a receber os candidatos por um protocolo, então
  knowledge não importa mais o cache v1. Somem `knowledge ↔ translation` e duas exceções.
- Jobs, artefatos e projetos em pacotes (REF-08, #276, primeira parte): `ayvu.jobs`, `ayvu.artifacts`,
  `ayvu.projects` e `ayvu.projects.profiles`. `artifacts.destination` deixa de importar formats: a
  composição passa o guarda de saída e a publicação do formato. Os adaptadores (stores SQLite e JSON,
  o esquema do projeto, a sessão HTTP, o acesso ao sistema de arquivos) passam a ser módulos públicos
  próprios, e o `__init__` de cada pacote exporta só o modelo e os casos de uso. Assim, importar o
  modelo não carrega mais SQLite nem HTTP, o que a REF-07 tinha passado a fazer em `provenance` e
  `preferences`. Um teste garante isso.
- Retomada em `ayvu.recovery` (REF-08, #276, segunda parte): `job_recovery` e `job_recovery_store`
  viram `recovery.service` e `recovery.store`. As regras puras de reaproveitamento de estágio vão
  para `resume_reuse`, porque o pipeline de tradução também as usa e fica abaixo de recovery.
  `preferences` e `provenance` ganham linhas próprias nas camadas, seguindo os imports reais:
  `provenance` lê o job que registra e por isso fica acima de jobs. Os ciclos caem de 11 para 6.
- Módulos folha em pacotes (REF-07, #275): `ayvu.network` (`policy`, `http`), `ayvu.preferences`
  (`model`, que junta `preferences` e `config_values`, além de `service`, `store` e `config_facade`),
  `ayvu.library`, `ayvu.provenance` e `ayvu.content` (`model` e `protection`, que era
  `translation_protection`). Cada pacote exporta só o que os outros módulos usam. `provenance`
  desce uma camada, então `preferences` o importa por regra e não mais por exceção.
  `content_use_cases` fica onde está até o dono decidir onde ele mora.
- Runtime v1 em quarentena (REF-06, #274): `legacy_translation`, `html_translate`, `translator`,
  `cache`, `cache_legacy_format`, `cache_legacy_stream`, `cache_admin_legacy_store`, `resume` e
  `legacy_resume` vão para `ayvu.v1`, que continua sendo o padrão sem rótulo de modelo. `v1` vira
  uma camada abaixo de `composition`, e um contrato impede as interfaces de importá-lo. Os módulos
  abaixo que ainda o importam ficam em exceções com a issue que remove cada uma. Os testes do v1
  vão para `tests/v1/`, e `CORE_TEST_FILES` passa a usar caminhos dentro de `tests/`.
- Composição fora dos módulos (REF-05, #273): os oito `*_composition.py` vão para
  `ayvu.composition.builders`, a raiz do CLI para `ayvu.composition.cli` e a do desktop
  para `ayvu.composition.desktop`. Cada raiz é um módulo público próprio, então o desktop
  não carrega a montagem do CLI. `CliProviderSession` vai para `ayvu.provider_session`,
  porque o preflight a usa, e os tipos `_Book*` saem de `cli_contracts` para a raiz do CLI.
  Nenhum módulo de capacidade importa um builder. `scripts/size_ratchet.py --move` leva as
  entradas de um arquivo movido sem mudar seus tamanhos.
- `cli_contracts.py` dividido (REF-04, #272, segunda parte): os erros de traduzir um livro
  (`PreflightError`, `PreflightPolicyError`, `BookRefused`, `TranslationDryRunCancelled`,
  `ProjectTranslationUnavailable`, `BatchOutputError`, `ResumeStateError`) vão para
  `ayvu.translation`, e `ProviderSetupError` para `ayvu.providers`. Os protocolos que só o
  CLI usa ficam com o CLI. Os ciclos entre a interface e jobs, providers e translation
  deixam de existir: 9 pares restam dos 12.
- Núcleo compartilhado `ayvu.kernel` (REF-04, #272, primeira parte): identificadores,
  validação de UTC, falhas e avisos tipados, o token de cancelamento e os valores de
  domínio (`domain.py`) saem de `jobs` e da raiz; o executor de migrações SQLite vira
  `ayvu.kernel.sqlite`. As classes mantêm os nomes, então os mesmos erros continuam sendo
  capturados. 36 dependências de outros módulos em `jobs` deixam de existir.
- Travas de arquitetura (REF-03, #271), no conjunto `core`: catraca de tamanho (arquivos
  até 400 linhas, funções até 80, com os maiores de hoje em `tests/size_ratchet.json`),
  `import-linter` com as camadas da decisão de estrutura de pacotes e as 46 violações de
  hoje, cada uma com a issue que a remove, e a checagem de API pública entre pacotes.
- Decisão da estrutura de pacotes (REF-02, #267), aceita pelo owner em 2026-11-10:
  `docs/architecture/decisions/package-structure.md`, com as decisões D1 a D15, a árvore alvo,
  o destino de cada arquivo atual, os ciclos e a issue que desfaz cada um. A D15 manda escrever
  em inglês o que for commitado; o registro foi traduzido sem mudar nenhuma decisão.
- Base da refatoração (REF-01, #266): `tests/test_persisted_identities.py` congela as
  tags de domínio, as versões e um digest de referência de cada identidade persistida
  (cache v1 e v2, plano, perfil, contexto, decisão de rede, memória aprovada, resultados
  brutos), independente de onde o código more. `scripts/arch_metrics.py` mede arquivos
  e funções grandes e os ciclos entre módulos; a medição inicial está em
  `docs/architecture/refactor-baseline.md`.
- Testes em três etapas (#261): `scripts/check.sh` na máquina local (com gancho
  `pre-push` opcional), `scripts/docker-tests.sh` em Ubuntu, Debian, Fedora e Arch,
  sem rede e sem arquivos privados, e um único job `ci-gate` no GitHub. Pull requests
  rodam os testes marcados `core` e o `main` roda a suite completa; disparo manual e
  tags `v*` cobrem Python 3.11 e 3.14. O Dependabot agrupa as atualizações de versão.
- Progresso de traducao foi extraido para `src/ayvu/cli_progress.py`.
- Responsabilidades do backend LibreTranslate foram separadas em classes e
  parsers menores.
- Erros estruturais de EPUB foram separados do relatorio de traducao.
- Formato de configuracao, estado de retomada e validacao final ganharam testes
  dedicados.

## 0.0.1 - Inicial

### Adicionado

- CLI `ayvu` para inspecionar, traduzir e extrair texto visivel de EPUBs
  locais.
- Backend HTTP inicial compativel com LibreTranslate.
- Cache SQLite para reaproveitar traducoes e retomar execucoes interrompidas.
- Glossario JSON opcional.
- Validacao basica do EPUB gerado.
- Relatorio final no terminal e opcao de salvar relatorio em Markdown.
