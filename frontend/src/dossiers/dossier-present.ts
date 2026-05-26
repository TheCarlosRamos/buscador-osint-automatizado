import type { DossierStatus, SourceConsultStatus } from '../api/types';

const dateFormatter = new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short',
  timeStyle: 'short',
});

export function formatDateTimePt(iso: string): string {
  return dateFormatter.format(new Date(iso));
}

export function dossierStatusLabel(status: DossierStatus): string {
  switch (status) {
    case 'completed':
      return 'Concluído';
    case 'approved':
      return 'Aprovado';
    case 'in_progress':
      return 'Em andamento';
    case 'failed':
      return 'Falhou';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

export function sourceConsultLabel(status: SourceConsultStatus): string {
  switch (status) {
    case 'success':
      return 'Sucesso';
    case 'failed':
      return 'Falha';
    case 'skipped':
      return 'Ignorada';
    case 'pending':
      return 'Pendente';
    default:
      return status;
  }
}
