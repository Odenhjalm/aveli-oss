import Head from 'next/head';
import Link from 'next/link';
import styles from '../styles/Home.module.css';

export default function Home() {
  return (
    <>
      <Head>
        <title>Aveli</title>
        <meta
          name="description"
          content="Aveli är en svensk lärandeupplevelse för utbildning, reflektion och personlig fördjupning."
        />
      </Head>
      <main className={styles.layout}>
        <header className={styles.hero}>
          <div className={styles.badge}>Demoversion</div>
          <h1>Aveli</h1>
          <p className={styles.lead}>
            En lugn, svensk lärandeupplevelse för dig som vill läsa, lyssna och
            följa din progression i kurser och reflekterande innehåll.
          </p>
          <div className={styles.links}>
            <Link href="#features" className={styles.primaryLink}>
              Utforska funktioner
            </Link>
            <Link href="/privacy" className={styles.secondaryLink}>
              Exempel på integritetssida
            </Link>
          </div>
        </header>

        <section id="features" className={styles.showcase}>
          <article className={styles.card}>
            <h2>Lärande</h2>
            <p>Kurser, lektioner och progression visas utifrån backendstyrd åtkomst.</p>
          </article>
          <article className={styles.card}>
            <h2>Reflektion</h2>
            <p>Innehållet är utbildande och personligt fördjupande, inte rådgivning.</p>
          </article>
          <article className={styles.card}>
            <h2>Trygghet</h2>
            <p>Sidorna för integritet, villkor och dataradering visar enbart exempel i den här versionen.</p>
          </article>
        </section>

        <footer className={styles.footer}>
          <nav>
            <Link href="/terms">Villkor</Link>
            <Link href="/privacy">Integritet</Link>
            <Link href="/gdpr">Radera data</Link>
          </nav>
          <p>Aveli · Demoversion</p>
        </footer>
      </main>
    </>
  );
}
