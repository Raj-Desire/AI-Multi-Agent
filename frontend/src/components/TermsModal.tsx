import React from "react";
import { Modal } from "./ui/Modal";
import { Button } from "./ui/Button";
import { ShieldCheck } from "lucide-react";

interface TermsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

const SECTIONS = [
  {
    title: "1. Acceptance of Terms",
    body: "By accessing or using AI Voice Platform at https://polite-cliff-00df4b60f.7.azurestaticapps.net, you agree to these Terms and Conditions on behalf of yourself and your organization.",
  },
  {
    title: "2. Description of Service",
    body: "AI Voice Platform is a multi-tenant cloud platform for configuring and operating automated spoken AI voice agents, inbound/outbound telephony campaigns, call transcriptions, lead intelligence analytics, and callback/appointment workflows.",
  },
  {
    title: "3. Account Access & Security",
    body: "Accounts are provisioned per organization by an authorized administrator. You are responsible for keeping credentials confidential and for all activity under your account. Attempting to bypass authentication, tenant isolation, or rate limits is prohibited.",
  },
  {
    title: "4. Telephony & Regulatory Compliance",
    body: "Customers are solely responsible for complying with all applicable telemarketing, Do-Not-Call (DNC), TCPA, GDPR, and call-recording consent laws. Using the Service for spam, fraud, harassment, or unlawful automated calling is strictly prohibited.",
  },
  {
    title: "5. AI Outputs & Customer Content",
    body: "AI-generated voice responses, transcripts, summaries, and lead scores are automated outputs and may contain inaccuracies. Customers are responsible for reviewing agent prompts, knowledge base documents, and campaign scripts before deployment.",
  },
  {
    title: "6. Customer Data & Third-Party Credentials",
    body: "Your organization retains ownership of its prospect lists, knowledge base files, and call records. Connected telephony, voice, and language-model credentials are stored encrypted at rest and used solely to run your configured workflows.",
  },
  {
    title: "7. Usage Credits & Quotas",
    body: "Calling and AI voice processing are metered against your organization's credit balance and concurrency limits. Active calls or campaigns may be paused or restricted when credits are exhausted.",
  },
  {
    title: "8. Suspension & Termination",
    body: "Desire Infoweb Pvt Ltd. may suspend or terminate access if we detect security abuse, unlawful calling activity, or material breach of these Terms.",
  },
  {
    title: "9. Disclaimer & Limitation of Liability",
    body: 'The Service is provided "as is" and "as available." To the maximum extent permitted by law, Desire Infoweb Pvt Ltd. is not liable for indirect or consequential damages, carrier outages, or regulatory penalties arising from customer-configured campaigns.',
  },
];

export const TermsModal: React.FC<TermsModalProps> = ({ isOpen, onClose }) => {
  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Terms & Conditions"
      description="AI Voice Platform • Desire Infoweb Pvt Ltd. • Updated December 18, 2026"
      maxWidth="lg"
      footer={
        <div className="w-full flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--color-muted)]">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
            Contact:{" "}
            <a
              href="mailto:vijay@desireinfoweb.com"
              className="text-[var(--color-primary)] hover:underline font-medium"
            >
              vijay@desireinfoweb.com
            </a>
          </span>
          <Button variant="primary" size="sm" onClick={onClose} className="cursor-pointer">
            Close
          </Button>
        </div>
      }
    >
      <div className="space-y-3">
        {SECTIONS.map((section) => (
          <div
            key={section.title}
            className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]/35 px-4 py-3"
          >
            <h4 className="text-xs font-semibold text-[var(--color-heading)]">{section.title}</h4>
            <p className="mt-1 text-xs leading-relaxed text-[var(--color-muted)]">{section.body}</p>
          </div>
        ))}
      </div>
    </Modal>
  );
};
