import { Navigate, Route, Routes } from 'react-router-dom';

import { DashboardPage, LoginPage, ProtectedRoute } from './auth';
import { DossierDetailPage, DossiersListPage } from './dossiers';

function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <DashboardPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/dossiers"
        element={
          <ProtectedRoute>
            <DossiersListPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/dossiers/:id"
        element={
          <ProtectedRoute>
            <DossierDetailPage />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default App;
