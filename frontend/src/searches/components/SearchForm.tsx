import { useEffect, useMemo, useRef, useState } from 'react';
import { listInquiries } from '../../api/inquiries';

import '../searches-pages.css';

import {
  Alert,
  Button,
  Card,
  FormField,
  Input,
} from '../../design-system/components';
import { formatPhoneMask, stripPhoneFormatting } from '../../lib/masks';
import {
  formatCpfMask,
  isValidCpf,
  stripCpfFormatting,
} from '../../lib/validators/cpf';
import { isValidInquiryNumber } from '../../lib/validators/inquiryNumber';
import type {
  CreateSearchRequest,
  SearchCriterionInput,
} from '../../api/types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const NAME_MIN = 3;

interface SearchFormState {
  inquiryNumber: string;
  cpf: string;
  name: string;
  email: string;
  phone: string;
  alias: string;
}

interface FieldErrors {
  inquiryNumber?: string;
  cpf?: string;
  name?: string;
  email?: string;
  phone?: string;
  alias?: string;
}

const initialState: SearchFormState = {
  inquiryNumber: '',
  cpf: '',
  name: '',
  email: '',
  phone: '',
  alias: '',
};

export interface SearchFormProps {
  /** Called with the validated payload. Form is responsible for shape; submit handler decides what to do (POST + navigate). */
  onSubmit: (payload: CreateSearchRequest) => Promise<void> | void;
  onCancel?: () => void;
  /** Surfaces submission errors above the form. */
  submitError?: string | null;
  submitting?: boolean;
}

/**
 * Issues #14 / #63 / #64 — investigator search form.
 *
 * Native HTML form (the codebase has no form library; matching pattern
 * established by ``MinhasBuscasPage`` filters). The submit button stays
 * disabled until: (a) inquiry-number passes the regex, (b) at least one
 * search term is non-empty AND each filled term passes its own validator
 * (typing an invalid CPF doesn't gate submission unless it's the only
 * term — but a filled invalid CPF must clear before submit).
 */
export function SearchForm({
  onSubmit,
  onCancel,
  submitError,
  submitting,
}: SearchFormProps) {
  const [values, setValues] = useState<SearchFormState>(initialState);
  const [touched, setTouched] = useState<
    Partial<Record<keyof SearchFormState, boolean>>
  >({});
  const [inquirySuggestions, setInquirySuggestions] = useState<string[]>([]);
  const [showInquiryDropdown, setShowInquiryDropdown] = useState(false);
  const inquiryPickerRef = useRef<HTMLDivElement | null>(null);

  // Close the inquiry suggestions dropdown on outside click / Escape (#330).
  // Without this the list stays open over the fields below until the user
  // re-clicks the trigger or picks an entry.
  useEffect(() => {
    if (!showInquiryDropdown) {
      return;
    }
    function handlePointerDown(event: MouseEvent) {
      if (
        inquiryPickerRef.current &&
        !inquiryPickerRef.current.contains(event.target as Node)
      ) {
        setShowInquiryDropdown(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setShowInquiryDropdown(false);
      }
    }
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [showInquiryDropdown]);

  function generateInquiryNumber(): string {
    const now = new Date();
    const year = now.getFullYear();
    const seq = String(Math.floor(Math.random() * 9000) + 1000);
    const court = String(Math.floor(Math.random() * 9000) + 1000);
    const unit = String(Math.floor(Math.random() * 90000) + 10000);
    const verifier = String(Math.floor(Math.random() * 9000) + 1000);
    return `${seq}-${year}.${court}.${unit}.${verifier}`;
  }

  useEffect(() => {
    listInquiries({ page: 1, pageSize: 50, sortDirection: 'desc' })
      .then((res) => setInquirySuggestions(res.items.map((i) => i.code)))
      .catch(() => {}); // suggestions are best-effort
  }, []);

  function handleField<K extends keyof SearchFormState>(key: K, value: string) {
    setValues((prev) => ({ ...prev, [key]: value }));
  }

  function handleBlur(key: keyof SearchFormState) {
    setTouched((prev) => ({ ...prev, [key]: true }));
  }

  const errors: FieldErrors = useMemo(() => {
    const e: FieldErrors = {};
    // Inquiry: required + format. Show error only after the user has
    // touched it (or attempted to submit) so the form doesn't yell on
    // first paint.
    if (!values.inquiryNumber.trim()) {
      e.inquiryNumber = 'Campo obrigatório';
    } else if (!isValidInquiryNumber(values.inquiryNumber)) {
      e.inquiryNumber = 'Formato esperado: XXXX-YYYY.ZZZZ.WWWWW.UUUU';
    }
    // Each filled term has its own format guard. Empty fields are fine
    // — the at-least-one rule catches the "form is empty" case below.
    if (values.cpf.trim() && !isValidCpf(values.cpf)) {
      e.cpf = 'CPF inválido';
    }
    if (values.name.trim() && values.name.trim().length < NAME_MIN) {
      e.name = `Nome deve ter ao menos ${NAME_MIN} caracteres`;
    }
    if (values.email.trim() && !EMAIL_RE.test(values.email.trim())) {
      e.email = 'E-mail inválido';
    }
    if (values.phone.trim() && stripPhoneFormatting(values.phone).length < 8) {
      e.phone = 'Telefone inválido';
    }
    return e;
  }, [values]);

  const filledTerms = useMemo(() => {
    const terms: {
      type: 'cpf' | 'name' | 'email' | 'phone' | 'alias';
      value: string;
      valid: boolean;
    }[] = [];
    const cpfDigits = stripCpfFormatting(values.cpf);
    if (cpfDigits) {
      terms.push({
        type: 'cpf',
        value: cpfDigits,
        valid: isValidCpf(values.cpf),
      });
    }
    if (values.name.trim()) {
      terms.push({
        type: 'name',
        value: values.name.trim(),
        valid: values.name.trim().length >= NAME_MIN,
      });
    }
    if (values.email.trim()) {
      terms.push({
        type: 'email',
        value: values.email.trim(),
        valid: EMAIL_RE.test(values.email.trim()),
      });
    }
    if (stripPhoneFormatting(values.phone)) {
      terms.push({
        type: 'phone',
        value: stripPhoneFormatting(values.phone),
        valid: stripPhoneFormatting(values.phone).length >= 8,
      });
    }
    if (values.alias.trim()) {
      terms.push({ type: 'alias', value: values.alias.trim(), valid: true });
    }
    return terms;
  }, [values]);

  const hasAtLeastOneValid = filledTerms.some((t) => t.valid);
  const allFilledTermsValid = filledTerms.every((t) => t.valid);
  const inquiryValid = isValidInquiryNumber(values.inquiryNumber);
  const submitDisabled =
    !inquiryValid || !hasAtLeastOneValid || !allFilledTermsValid || submitting;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTouched({
      inquiryNumber: true,
      cpf: true,
      name: true,
      email: true,
      phone: true,
      alias: true,
    });
    if (submitDisabled) {
      return;
    }
    const cpfTerm = filledTerms.find((t) => t.type === 'cpf');
    const criterios: SearchCriterionInput[] = filledTerms
      .filter((t) => t.type !== 'cpf')
      .map((t) => ({ criterionType: t.type, criterionValue: t.value }));
    const payload: CreateSearchRequest = {
      inquiryNumber: values.inquiryNumber.trim(),
      criterios,
    };
    if (cpfTerm) {
      payload.cpf = cpfTerm.value;
    }
    await onSubmit(payload);
  }

  return (
    <form className="search-form" onSubmit={handleSubmit} noValidate>
      <Card>
        <header className="search-form__header">
          <p className="search-form__eyebrow">Difraudes · CORF / PCDF</p>
          <h1 className="search-form__title">Nova busca</h1>
          <p className="search-form__lede">
            Informe o número do inquérito e ao menos um termo de busca. Os
            campos abaixo cobrem os tipos de entrada previstos no RF01.
          </p>
        </header>

        {submitError ? (
          <Alert tone="error" title="Não foi possível iniciar a busca">
            {submitError}
          </Alert>
        ) : null}

        <fieldset className="search-form__fieldset">
          <legend className="search-form__legend">
            Identificação do inquérito
          </legend>
          <FormField
            label="Número do inquérito *"
            htmlFor="search-form-inquiry"
            error={touched.inquiryNumber ? errors.inquiryNumber : undefined}
            helperText="Formato: XXXX-YYYY.ZZZZ.WWWWW.UUUU · será registrado automaticamente se for novo"
          >
            <div className="search-form__inquiry-row">
              <Input
                id="search-form-inquiry"
                value={values.inquiryNumber}
                onChange={(e) => handleField('inquiryNumber', e.target.value)}
                onBlur={() => handleBlur('inquiryNumber')}
                placeholder="0000-0000.0000.00000.0000"
                mono
                invalid={Boolean(touched.inquiryNumber && errors.inquiryNumber)}
                required
              />
              <button
                type="button"
                className="search-form__inquiry-trigger"
                onClick={() => handleField('inquiryNumber', generateInquiryNumber())}
                title="Gerar número automaticamente"
                aria-label="Gerar número de inquérito automaticamente"
              >
                <svg xmlns="http://www.w3.org/2000/svg" height="18" width="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <path d="M17.65 6.35C16.2 4.9 14.21 4 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08c-.82 2.33-3.04 4-5.65 4-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/>
                </svg>
              </button>
              {inquirySuggestions.length > 0 ? (
                <div className="search-form__inquiry-picker" ref={inquiryPickerRef}>
                  <button
                    type="button"
                    className="search-form__inquiry-trigger"
                    onClick={() => setShowInquiryDropdown((v) => !v)}
                    aria-label="Selecionar inquérito existente"
                    title="Inquéritos existentes"
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" height="18" width="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                      <path d="M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z"/>
                    </svg>
                  </button>
                  {showInquiryDropdown ? (
                    <ul className="search-form__inquiry-dropdown">
                      {inquirySuggestions.map((code) => (
                        <li key={code}>
                          <button
                            type="button"
                            onClick={() => {
                              handleField('inquiryNumber', code);
                              setShowInquiryDropdown(false);
                            }}
                          >
                            {code}
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ) : null}
            </div>
          </FormField>
        </fieldset>

        <fieldset className="search-form__fieldset">
          <legend className="search-form__legend">
            Termos de busca <span aria-hidden="true">·</span>
            <span className="search-form__legend-hint">
              informe ao menos um
            </span>
          </legend>

          <FormField
            label="CPF"
            htmlFor="search-form-cpf"
            error={touched.cpf ? errors.cpf : undefined}
            helperText="Apenas dígitos do CPF do investigado"
          >
            <Input
              id="search-form-cpf"
              value={values.cpf}
              onChange={(e) =>
                handleField('cpf', formatCpfMask(e.target.value))
              }
              onBlur={() => handleBlur('cpf')}
              placeholder="000.000.000-00"
              inputMode="numeric"
              autoComplete="off"
              mono
              invalid={Boolean(touched.cpf && errors.cpf)}
            />
          </FormField>

          <div className="search-form__row">
            <FormField
              label="Nome completo"
              htmlFor="search-form-name"
              error={touched.name ? errors.name : undefined}
            >
              <Input
                id="search-form-name"
                value={values.name}
                onChange={(e) => handleField('name', e.target.value)}
                onBlur={() => handleBlur('name')}
                placeholder="Ex.: Joana da Silva"
                autoComplete="off"
                invalid={Boolean(touched.name && errors.name)}
              />
            </FormField>

            <FormField
              label="E-mail"
              htmlFor="search-form-email"
              error={touched.email ? errors.email : undefined}
            >
              <Input
                id="search-form-email"
                type="email"
                value={values.email}
                onChange={(e) => handleField('email', e.target.value)}
                onBlur={() => handleBlur('email')}
                placeholder="usuario@exemplo.com"
                autoComplete="off"
                invalid={Boolean(touched.email && errors.email)}
              />
            </FormField>
          </div>

          <div className="search-form__row">
            <FormField label="Telefone" htmlFor="search-form-phone" error={touched.phone ? errors.phone : undefined}>
              <Input
                id="search-form-phone"
                value={values.phone}
                onChange={(e) =>
                  handleField('phone', formatPhoneMask(e.target.value))
                }
                onBlur={() => handleBlur('phone')}
                placeholder="(00) 00000-0000"
                inputMode="tel"
                autoComplete="off"
                mono
                invalid={Boolean(touched.phone && errors.phone)}
              />
            </FormField>

            <FormField label="Apelido / vulgo" htmlFor="search-form-alias">
              <Input
                id="search-form-alias"
                value={values.alias}
                onChange={(e) => handleField('alias', e.target.value)}
                onBlur={() => handleBlur('alias')}
                placeholder="Ex.: Zé do Bairro"
                autoComplete="off"
              />
            </FormField>
          </div>
        </fieldset>

        <div className="search-form__actions">
          {onCancel ? (
            <Button
              type="button"
              variant="secondary"
              onClick={onCancel}
              disabled={submitting}
            >
              Cancelar
            </Button>
          ) : null}
          <Button
            type="submit"
            variant="primary"
            disabled={submitDisabled}
            loading={submitting}
          >
            Iniciar busca
          </Button>
        </div>
      </Card>
    </form>
  );
}
