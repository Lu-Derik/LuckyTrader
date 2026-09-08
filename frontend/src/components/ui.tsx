import type { PropsWithChildren } from 'react'

export function Card({ children, className = '' }: PropsWithChildren<{ className?: string }>) {
  return (
    <div className={`bg-panel border border-border rounded-xl p-4 ${className}`}>{children}</div>
  )
}

export function Field({
  label,
  children,
}: PropsWithChildren<{ label: string }>) {
  return (
    <label className="block mb-3">
      <span className="block text-xs text-muted mb-1">{label}</span>
      {children}
    </label>
  )
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={`w-full bg-panel-2 border border-border rounded-lg px-3 py-2 text-text outline-none focus:border-accent ${props.className ?? ''}`}
    />
  )
}

export function Button({
  variant = 'primary',
  className = '',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'danger' | 'ghost' }) {
  const styles = {
    primary: 'bg-accent text-white hover:opacity-90',
    danger: 'bg-down text-white hover:opacity-90',
    ghost: 'bg-transparent border border-border text-text hover:bg-panel-2',
  }[variant]
  return (
    <button
      {...props}
      className={`px-4 py-2 rounded-lg font-medium disabled:opacity-40 disabled:cursor-not-allowed transition ${styles} ${className}`}
    />
  )
}

export function Badge({ children, tone = 'default' }: PropsWithChildren<{ tone?: 'default' | 'up' | 'down' }>) {
  const styles = {
    default: 'bg-panel-2 text-muted',
    up: 'bg-up/15 text-up',
    down: 'bg-down/15 text-down',
  }[tone]
  return <span className={`px-2 py-0.5 rounded text-xs font-medium ${styles}`}>{children}</span>
}
