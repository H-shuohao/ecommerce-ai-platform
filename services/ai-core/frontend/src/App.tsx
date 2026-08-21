import { Navigate, Route, Routes } from "react-router-dom";
import { Shell } from "./components/Shell";
import { DashboardPage } from "./pages/DashboardPage";
import { PresalesPage } from "./pages/PresalesPage";
import { OperationsPage } from "./pages/OperationsPage";
import { EditorialPage } from "./pages/EditorialPage";
import { TasksPage } from "./pages/TasksPage";
import { DataAssetsPage } from "./pages/DataAssetsPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { LoginPage } from "./pages/LoginPage";
import { ProductsPage } from "./pages/ProductsPage";
import { OrdersPage } from "./pages/OrdersPage";
import { InventoryPage } from "./pages/InventoryPage";
import { SelfCheckPage } from "./pages/SelfCheckPage";

export function App() {
  return <Routes>
    <Route path="/workbench/login" element={<LoginPage />} />
    <Route path="/workbench" element={<Shell />}>
      <Route index element={<DashboardPage />} />
      <Route path="products" element={<ProductsPage />} />
      <Route path="orders" element={<OrdersPage />} />
      <Route path="inventory" element={<InventoryPage />} />
      <Route path="service" element={<PresalesPage />} />
      <Route path="analytics" element={<OperationsPage />} />
      <Route path="analytics/content" element={<EditorialPage />} />
      <Route path="admin/tasks" element={<TasksPage />} />
      <Route path="admin/data-assets" element={<DataAssetsPage />} />
      <Route path="admin/ai-governance" element={<EvaluationPage />} />
      <Route path="admin/self-check" element={<SelfCheckPage />} />
      <Route path="presales" element={<Navigate to="/workbench/service" replace />} />
      <Route path="operations" element={<Navigate to="/workbench/analytics" replace />} />
      <Route path="editorial" element={<Navigate to="/workbench/analytics/content" replace />} />
      <Route path="system/tasks" element={<Navigate to="/workbench/admin/tasks" replace />} />
      <Route path="system/data-assets" element={<Navigate to="/workbench/admin/data-assets" replace />} />
      <Route path="system/evaluation" element={<Navigate to="/workbench/admin/ai-governance" replace />} />
      <Route path="system/health" element={<Navigate to="/workbench/admin/self-check" replace />} />
    </Route>
    <Route path="*" element={<Navigate to="/workbench" replace />} />
  </Routes>;
}
