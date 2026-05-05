import { Navigate, Route, Routes } from 'react-router-dom';

import { GerenciarUsuariosPage, ScrapersHealthPage } from './admin';
import { AuditLogPage } from './audit';
import { DashboardPage, LoginPage, ProtectedRoute } from './auth';
import { DossierDetailPage, DossiersListPage } from './dossiers';
import { AppLayout, RoleGuard } from './layout';
import { MinhasBuscasPage } from './searches';

function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        <Route path="/" element={<DashboardPage />} />
        <Route path="/searches" element={<MinhasBuscasPage />} />
        <Route path="/dossiers" element={<DossiersListPage />} />
        <Route path="/dossiers/:id" element={<DossierDetailPage />} />
        <Route
          path="/audit-log"
          element={
            <RoleGuard allowed={['SUPERVISOR', 'ADMINISTRATOR']}>
              <AuditLogPage />
            </RoleGuard>
          }
        />
        <Route
          path="/admin/users"
          element={
            <RoleGuard allowed={['ADMINISTRATOR']}>
              <GerenciarUsuariosPage />
            </RoleGuard>
          }
        />
        <Route
          path="/admin/scrapers"
          element={
            <RoleGuard allowed={['ADMINISTRATOR']}>
              <ScrapersHealthPage />
            </RoleGuard>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default App;
