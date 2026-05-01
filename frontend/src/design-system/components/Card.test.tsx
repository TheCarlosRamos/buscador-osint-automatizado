import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';

import { Card } from './Card';

describe('Card', () => {
  it('renders children inside ds-card', () => {
    render(
      <Card>
        <span>content</span>
      </Card>,
    );
    expect(screen.getByText('content').parentElement).toHaveClass('ds-card');
  });

  it('applies elevated modifier when set', () => {
    render(
      <Card elevated>
        <span>content</span>
      </Card>,
    );
    expect(screen.getByText('content').parentElement).toHaveClass(
      'ds-card--elevated',
    );
  });
});
