import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { Button } from './Button';

describe('Button', () => {
  it.each(['primary', 'secondary', 'gold', 'danger', 'ghost'] as const)(
    'applies the %s variant class',
    (variant) => {
      render(<Button variant={variant}>Action</Button>);
      const button = screen.getByRole('button', { name: 'Action' });
      expect(button).toHaveClass(`ds-button--${variant}`);
    },
  );

  it.each(['lg', 'sm'] as const)('applies the %s size class', (size) => {
    render(
      <Button size={size} variant="primary">
        Action
      </Button>,
    );
    expect(screen.getByRole('button')).toHaveClass(`ds-button--${size}`);
  });

  it('forwards click handler', async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Click</Button>);
    await userEvent.click(screen.getByRole('button'));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('disables the button while loading and sets aria-busy', () => {
    render(<Button loading>Click</Button>);
    const button = screen.getByRole('button');
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('aria-busy', 'true');
  });
});
