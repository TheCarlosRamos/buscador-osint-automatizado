# Política de Governança e Retenção de Dados (Storage)

Este documento estabelece as diretrizes de armazenamento, segurança e ciclo de vida dos arquivos gerenciados pelo sistema OSINT no SeaweedFS, visando conformidade com a LGPD e garantia da Cadeia de Custódia.

## 1. Estrutura de Armazenamento (Topologia)
Para otimizar a gestão de infraestrutura e facilitar a aplicação de políticas, o sistema utiliza uma organização baseada em **Buckets** e **Prefixos Lógicos**.

* **Bucket Principal:** `bucket-evidencias-pcdf`
    * `/buscas/{id}/evidencias/`: Capturas de tela, arquivos baixados e mídias brutas.
    * `/buscas/{id}/dossier/`: Relatórios finais consolidados em PDF.
* **Bucket Temporário:** `bucket-raw-data-pcdf` (Opcional)
    * `/scrapes/`: Dados JSON/HTML brutos de raspagens intermediárias.

## 2. Integridade e Imutabilidade (Cadeia de Custódia)
Para garantir que as evidências não sejam alteradas ou deletadas indevidamente durante uma investigação, aplicamos o conceito de **WORM (Write Once, Read Many)**.

* **Object Locking:** Habilitado para o prefixo `/dossier/` e `/evidencias/`.
    * Para isso sempre que for criar um bucket utilize esse formato:
    * ```
      s3.create_bucket(
        Bucket=NOME_DO_BUCKET,
        ObjectLockEnabledForBucket=True
      )
      ```
* **Funcionamento:** Uma vez que um dossiê é finalizado e salvo, qualquer tentativa de sobrescrita ou deleção manual será bloqueada pelo Storage por um período de retenção definido ou até a conclusão do inquérito.
* **Versioning:** O versionamento deve estar ativo no bucket principal para permitir a recuperação de estados anteriores em caso de erro sistêmico.

## 3. Políticas de Ciclo de Vida (Lifecycle)
Em conformidade com o **Art. 16 da LGPD**, os dados devem ser excluídos quando deixarem de ser necessários para a finalidade que motivou sua coleta.

| Tipo de Dado | Regra de Retenção (Desenvolvimento) | Regra de Retenção (Produção) | Ação de Ciclo de Vida |
| :--- | :--- | :--- | :--- |
| **Dados Brutos (Raw)** | 15 dias | 90 dias | Exclusão Automática |
| **Evidências (Ativas)** | Enquanto a busca estiver ativa | Até o fechamento do inquérito | Manter no Standard Storage |
| **Dossiês Finalizados** | 30 dias | Prazo legal (ex: 5 anos) | Mover para Cold Storage (Archive) |

## 4. Conformidade LGPD
O sistema implementa o "Direito à Eliminação" através de automações no Storage:
* **Minimização:** Dados brutos de raspagens que não foram convertidos em evidência são deletados automaticamente após 90 dias.
* **Segurança:** Acesso aos buckets é restrito via políticas de IAM (Identity and Access Management) vinculadas ao serviço do Backend.
