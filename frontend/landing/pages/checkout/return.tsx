import Head from 'next/head';
import Link from 'next/link';
import styles from '../../styles/CheckoutStatus.module.css';

export default function CheckoutReturn() {
  const appLink = process.env.NEXT_PUBLIC_APP_URL?.trim();

  return (
    <>
      <Head>
        <title>Checkout är inte aktiv | Aveli</title>
        <meta
          name="description"
          content="Aveli iOS 1.0 använder inte aktiva köp eller prenumerationer i den publika elevlanseringen."
        />
      </Head>
      <main className={styles.page}>
        <section className={styles.card}>
          <span className={styles.badge}>Aveli iOS 1.0</span>
          <h1 className={styles.title}>Checkout är inte aktiv</h1>
          <p className={styles.lead}>
            Den publika elevlanseringen är kostnadsfri och läsande. Den här
            sidan bekräftar inte köp, medlemsstatus eller åtkomst.
          </p>

          <div className={styles.help}>
            <ul className={styles.list}>
              <li>Åtkomst avgörs av Avelis backend.</li>
              <li>Öppna appen för att hämta aktuell konto- och åtkomststatus.</li>
              <li>Kontakta support@example.invalid om något ser fel ut.</li>
            </ul>
          </div>

          <div className={styles.actions}>
            <Link href="/" className={`${styles.button} ${styles.secondary}`}>
              Till startsidan
            </Link>
            {appLink && (
              <a className={`${styles.button} ${styles.primary}`} href={appLink} rel="noreferrer">
                Öppna appen
              </a>
            )}
          </div>
        </section>
      </main>
    </>
  );
}
