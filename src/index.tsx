import { FC, useState } from "react";
import { DropdownItem, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { definePlugin } from "@decky/api";
import { FaRobot } from "react-icons/fa";
import { StatusAndVoice } from "./components/StatusAndVoice";
import { SuggestionsPanel } from "./components/SuggestionsPanel";
import { ModelSetupView } from "./components/ModelSetupView";
import { PermissionsChecklist } from "./components/PermissionsChecklist";
import { AuditLogView } from "./components/AuditLogView";

type TabId = "voice" | "suggestions" | "setup" | "permissions" | "audit";

const TAB_OPTIONS = [
  { data: "voice", label: "Status & Voice" },
  { data: "suggestions", label: "Proactive Suggestions" },
  { data: "setup", label: "Model & Hardware Setup" },
  { data: "permissions", label: "Permissions" },
  { data: "audit", label: "Audit Log" },
];

const Content: FC = () => {
  const [activeTab, setActiveTab] = useState<TabId>("voice");

  return (
    <div>
      <PanelSection>
        <PanelSectionRow>
          <DropdownItem
            label="View"
            rgOptions={TAB_OPTIONS}
            selectedOption={activeTab}
            onChange={(opt) => setActiveTab(opt.data as TabId)}
          />
        </PanelSectionRow>
      </PanelSection>

      {activeTab === "voice" && <StatusAndVoice />}
      {activeTab === "suggestions" && <SuggestionsPanel />}
      {activeTab === "setup" && <ModelSetupView />}
      {activeTab === "permissions" && <PermissionsChecklist />}
      {activeTab === "audit" && <AuditLogView />}
    </div>
  );
};

export default definePlugin(() => {
  return {
    name: "gAIben",
    titleView: <div className={staticClasses.Title}>gAIben</div>,
    content: <Content />,
    icon: <FaRobot />,
    onDismount() {
      console.log("gAIben frontend unmounted");
    },
  };
});
