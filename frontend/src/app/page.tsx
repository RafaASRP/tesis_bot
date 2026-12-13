import VoiceAssistantUI from "@/components/VoiceAssistantUI";

export const dynamic = "force-dynamic";

export default function Home() {
  return (
    <div className="w-full max-w-7xl mx-auto flex flex-col items-center justify-center space-y-4 md:space-y-6 py-2 md:py-4">
      <section className="text-center max-w-3xl px-2">
        <h2 className="text-3xl md:text-4xl font-bold text-gov-primary mb-2">GovAssist Core</h2>
        <p className="text-gov-muted text-base md:text-xl leading-relaxed">
          Asistente virtual de trámites federales por voz.
        </p>
      </section>
      <VoiceAssistantUI />
    </div>
  );
}
