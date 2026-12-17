import type { AppProps } from 'next/app';
import Head from 'next/head';
import '../styles/globals.css';

export default function App({ Component, pageProps }: AppProps) {
  return (
    <>
      <Head>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>Aveli</title>
        <link rel="icon" href="/favicon.ico?v=aveli-logo-20261105-v2" />
        <link rel="icon" type="image/png" href="/favicon.png?v=aveli-logo-20261105-v2" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png?v=aveli-logo-20261105-v2" />
        <link rel="manifest" href="/manifest.json?v=aveli-logo-20261105-v2" />
      </Head>
      <Component {...pageProps} />
    </>
  );
}
