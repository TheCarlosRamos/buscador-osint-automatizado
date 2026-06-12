import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { listInquiriesMock } = vi.hoisted(() => ({
  listInquiriesMock: vi.fn(),
}));

vi.mock('../../api/inquiries', () => ({
  listInquiries: listInquiriesMock,
}));

import { SearchForm } from './SearchForm';

const VALID_INQUIRY = '0001-2026.0001.12345.0001';
const VALID_CPF = '111.444.777-35';

describe('SearchForm', () => {
  beforeEach(() => {
    listInquiriesMock.mockReset();
    // Default: no existing inquiries (suggestions picker hidden).
    listInquiriesMock.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      pageSize: 50,
    });
  });

  it('closes the inquiry suggestions dropdown on Escape (#330)', async () => {
    const user = userEvent.setup();
    listInquiriesMock.mockResolvedValue({
      items: [{ code: '0001-2026.0001.12345.0001' }],
      total: 1,
      page: 1,
      pageSize: 50,
    });
    render(<SearchForm onSubmit={vi.fn()} />);

    // Wait for suggestions to load, then open the picker.
    const trigger = await screen.findByRole('button', {
      name: /Selecionar inquérito existente/i,
    });
    await user.click(trigger);
    expect(
      screen.getByRole('button', { name: '0001-2026.0001.12345.0001' }),
    ).toBeInTheDocument();

    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(
        screen.queryByRole('button', { name: '0001-2026.0001.12345.0001' }),
      ).not.toBeInTheDocument();
    });
  });

  it('keeps submit disabled until inquiry + at least one valid term is filled', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<SearchForm onSubmit={onSubmit} />);

    const submit = screen.getByRole('button', { name: /Iniciar busca/i });
    expect(submit).toBeDisabled();

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    expect(submit).toBeDisabled(); // inquiry alone is not enough

    await user.type(screen.getByLabelText(/Nome completo/i), 'Joana');
    expect(submit).not.toBeDisabled();
  });

  it('rejects an invalid CPF as the only term and unblocks once corrected', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<SearchForm onSubmit={onSubmit} />);

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    await user.type(screen.getByLabelText(/^CPF/i), '11111111111');
    expect(screen.getByRole('button', { name: /Iniciar busca/i })).toBeDisabled();

    await user.clear(screen.getByLabelText(/^CPF/i));
    await user.type(screen.getByLabelText(/^CPF/i), VALID_CPF);
    expect(
      screen.getByRole('button', { name: /Iniciar busca/i }),
    ).not.toBeDisabled();
  });

  it('renders inquiry-format error after the field is touched', async () => {
    const user = userEvent.setup();
    render(<SearchForm onSubmit={vi.fn()} />);

    const inquiry = screen.getByLabelText(/Número do inquérito/i);
    await user.type(inquiry, '12345');
    await user.tab();
    expect(
      screen.getByText(/Formato esperado: XXXX-YYYY/i),
    ).toBeInTheDocument();
  });

  it('submits a CPF-only payload as a top-level cpf field', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<SearchForm onSubmit={onSubmit} />);

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    await user.type(screen.getByLabelText(/^CPF/i), VALID_CPF);
    await user.click(screen.getByRole('button', { name: /Iniciar busca/i }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith({
      inquiryNumber: VALID_INQUIRY,
      cpf: '11144477735',
      criterios: [],
    });
  });

  it('submits criterios-only when CPF is empty', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<SearchForm onSubmit={onSubmit} />);

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    await user.type(screen.getByLabelText(/Nome completo/i), 'Joana da Silva');
    await user.type(
      screen.getByLabelText(/E-mail/i),
      'joana@example.com',
    );
    await user.click(screen.getByRole('button', { name: /Iniciar busca/i }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    const payload = onSubmit.mock.calls[0][0];
    expect(payload.cpf).toBeUndefined();
    expect(payload.inquiryNumber).toBe(VALID_INQUIRY);
    expect(payload.criterios).toEqual([
      { criterionType: 'name', criterionValue: 'Joana da Silva' },
      { criterionType: 'email', criterionValue: 'joana@example.com' },
    ]);
  });

  it('renders the API error above the form when surfaced from props', () => {
    render(
      <SearchForm
        onSubmit={vi.fn()}
        submitError="Não foi possível iniciar a busca. Tente novamente em instantes."
      />,
    );
    expect(
      screen.getByText(
        /Não foi possível iniciar a busca. Tente novamente em instantes./i,
      ),
    ).toBeInTheDocument();
  });

  it('disables the submit button while submitting prop is true', () => {
    render(<SearchForm onSubmit={vi.fn()} submitting />);
    expect(screen.getByRole('button', { name: /Iniciar busca/i })).toBeDisabled();
  });
});
