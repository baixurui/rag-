import { useEffect, useState } from 'react';
import { AppLayout } from './layout';

function getHashPath() {
  const raw = window.location.hash.replace(/^#/, '') || '/dashboard';
  const q = raw.indexOf('?');
  return q >= 0 ? raw.slice(0, q) : raw;
}

export function AppRouter() {
  const [fullHash, setFullHash] = useState(() => window.location.hash.replace(/^#/, '') || '/dashboard');
  const path = fullHash.indexOf('?') >= 0 ? fullHash.slice(0, fullHash.indexOf('?')) : fullHash;

  useEffect(() => {
    const onHashChange = () => setFullHash(window.location.hash.replace(/^#/, '') || '/dashboard');
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  return <AppLayout path={path} />;
}
