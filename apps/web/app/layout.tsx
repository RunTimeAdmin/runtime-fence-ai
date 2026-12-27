import './globals.css'

export const metadata = {
  title: 'Runtime Fence - AI Agent Safety',
  description: 'Because every AI needs an off switch.',
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  )
}