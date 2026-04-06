from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

def add_slide(prs, title, content_list):
    # Use title and bullet outline layout (index 1)
    slide_layout = prs.slide_layouts[1]
    slide = prs.slides.add_slide(slide_layout)
    
    # Set title
    title_placeholder = slide.shapes.title
    title_placeholder.text = title
    
    # Set content
    body_shape = slide.shapes.placeholders[1]
    tf = body_shape.text_frame
    
    for i, content in enumerate(content_list):
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        p.text = content
        p.font.size = Pt(20)

        # Basic indentation check if line starts with specific characters or spaces
        if content.startswith("    ") or content.startswith("\t") or content.startswith("o "):
            p.level = 1
            p.font.size = Pt(18)
        elif content.startswith("- "):
             p.level = 0
             p.font.size = Pt(20)

prs = Presentation()

# Title Slide
title_slide_layout = prs.slide_layouts[0]
slide = prs.slides.add_slide(title_slide_layout)
title = slide.shapes.title
subtitle = slide.placeholders[1]
title.text = "Agentic AI Application Platform"
subtitle.text = "Internals of Application Servers\nGroup B Hackthon-2"


add_slide(prs, "1. Introduction", [
    "Artificial Intelligence applications are evolving from simple model-based systems to agent-driven systems.",
    "These systems can reason, plan, and interact with multiple tools.",
    "Building such systems is still complex due to a lack of standardization and scalable execution frameworks.",
    "We introduce a Distributed Agentic AI Application Platform to build, package, and run AI applications.",
    "Platform components include models, tools, agents, and orchestration logic.",
    "Uses a master-worker architecture with a message-driven communication system for distributed execution.",
    "Parallel agent execution improves scalability and efficiency."
])

add_slide(prs, "2. Problem Statement", [
    "Current AI systems face several limitations:",
    "- Monolithic Design: AI applications are tightly coupled, making them hard to extend or reuse.",
    "- Lack of Standardization: No unified structure to define models, tools, agents, and workflows.",
    "- Scalability Issues: Most systems run on a single process or machine.",
    "- Complex Deployment: Difficult to package and deploy AI applications consistently.",
    "- Inefficient Execution: No proper mechanism to distribute tasks across multiple workers."
])

add_slide(prs, "3. Proposed Solution", [
    "A Distributed Agentic AI Platform built on a master-worker architecture.",
    "The system features:",
    "- Central orchestrator (master) to manage tasks.",
    "- Kafka as a communication layer for asynchronous messaging.",
    "- Distributes execution across multiple worker nodes.",
    "- SDK to define agents and tools.",
    "- Integrates LLMs for intelligent reasoning and response generation.",
    "Self-contained Microservice-like Applications:",
    "- Own requirements.txt (dependencies)",
    "- Own .env (configuration and API keys)"
])


add_slide(prs, "4. Software Architecture", [
    "Four Major Layers:",
    "1. Application Layer: Handles user interaction and defines workflows.",
    "2. SDK Layer: Provides abstractions for agents and tools.",
    "3. Orchestration Layer (Master): Manages task distribution.",
    "4. Execution Layer (Workers): Performs actual computation.",
    "Infrastructure Layer: Runtime, communication, deployment environment.",
    "Kafka is the communication backbone, enabling decoupled, asynchronous interaction."
])

add_slide(prs, "4.2 Component Breakdown", [
    "Master Node:",
    "- Central controller. Receives tasks, serializes, publishes to Kafka.",
    "- Listens for results from workers and ensures proper routing.",
    "Worker Node:",
    "- Subscribes to Kafka, processes tasks, executes tools, publishes results.",
    "Kafka (Communication Layer):",
    "- Distributed message broker for asynchronous communication.",
    "- Decouples master/worker, enabling horizontal scaling.",
    "Runtime Environment:",
    "- Isolated app environments prevent cross-dependency conflicts."
])

add_slide(prs, "4.3 Internal Architecture (Per Node)", [
    "Inside Master:",
    "- Task Manager: Handles incoming requests.",
    "- Kafka Producer: Publishes tasks to Kafka.",
    "- Result Listener: Consumes results from Kafka.",
    "Inside Worker:",
    "- Kafka Consumer: Listens for tasks.",
    "- Task Executor: Executes assigned logic.",
    "- Result Producer: Sends execution results back."
])

add_slide(prs, "5. System Design (Master-Worker Model)", [
    "The system uses a Master-Worker Model:",
    "- Master assigns tasks.",
    "- Workers execute tasks independently.",
    "- Results are returned asynchronously.",
    "Benefits of this design:",
    "- Parallel task execution.",
    "- Efficient resource utilization.",
    "- Easy horizontal scalability by adding more workers."
])

add_slide(prs, "5.2 & 5.3 Communication and Topics", [
    "Communication Design (Producer-Consumer):",
    "- Master: Producer (for tasks) and Consumer (for results).",
    "- Workers: Consumers (for tasks) and Producers (for results).",
    "Provides reliable, asynchronous message passing & fault tolerance.",
    "Topic Design:",
    "- tasks: Serialized task requests from the master.",
    "- results: Execution results from the workers."
])

add_slide(prs, "6. Workflow / Execution Flow", [
    "End-to-End Flow:",
    "1. User input via CLI -> App layer processes -> Prepares task.",
    "2. Task to Master Node -> Publishes to Kafka tasks topic.",
    "3. Worker consumes task -> Executes required tool/agent.",
    "4. Result published back to Kafka results topic.",
    "5. Master retrieves result -> App formats -> User views final output.",
    "Task Lifecycle stages:",
    "Created -> Queued -> Consumed -> Executing -> Completed."
])


add_slide(prs, "7. Sequence Diagram Execution", [
    "Request Execution Sequence:",
    "- User -> Application -> Master",
    "- Master -> Kafka -> Worker",
    "- Worker -> Kafka -> Master",
    "- Master -> Application -> User",
    "Multi-Worker Execution:",
    "- Tasks distributed across multiple workers.",
    "- Execution is completely parallel.",
    "- Results are aggregated asynchronously."
])

add_slide(prs, "8. Platform Structure", [
    "Modular and layered repository structure.",
    "System Layer (system/): Core infrastructure",
    "- SDK: Abstractions for tools, agents, workflows.",
    "- Orchestrator: Master node implementation.",
    "- Worker: Task execution layer.",
    "- Packager: Preparing and packaging application tasks.",
    "- Scripts: Initialization helpers.",
    "Application Layer (apps/): Self-contained agentic apps with own configs."
])

add_slide(prs, "9. Application Structure (Agentic AI Apps)", [
    "Every application is built with core components:",
    "Models:",
    "- Interface with LLMs for reasoning and generation.",
    "Tools:",
    "- Modular functions for specific tasks.",
    "Agents:",
    "- Decision makers managing logic and tool usage.",
    "Orchestration:",
    "- Defines workflows and task flows between tools."
])

add_slide(prs, "10 & 11. Implementation & Setup", [
    "Technologies Used:",
    "- Python, Kafka, Docker, FastAPI, LLM APIs (Gemini/OpenAI).",
    "Deployment Setup:",
    "- Separate Kafka broker.",
    "- Master orchestrator + Multiple Independent worker processes.",
    "Execution Setup:",
    "1. Start Kafka and Zookeeper.",
    "2. Run the master node.",
    "3. Start one or more worker nodes.",
    "4. Run the desired application."
])

add_slide(prs, "12 & 13. Results & Key Features", [
    "Execution Output:",
    "- Task input, intermediate logs, final processed result.",
    "- Multi-worker execution demonstrates parallel tasks and load distribution.",
    "Key Features:",
    "- Distributed master-worker architecture.",
    "- Kafka-based asynchronous messaging.",
    "- Modular SDK for apps and Tool-based execution model.",
    "- Integrated LLM reasoning workflows.",
    "- Complete Application-level isolation."
])

add_slide(prs, "14 & 15. Novelty & Challenges", [
    "Novelty:",
    "- Combines agentic AI with distributed architecture.",
    "- Independent, self-contained application environments.",
    "- Bridges LLM reasoning directly with system-level distributed execution.",
    "Challenges Faced:",
    "- Designing robust asynchronous communication flows.",
    "- Debugging distributed, decoupled components.",
    "- Extending a modular and reusable SDK handling strict environment isolation."
])

add_slide(prs, "16. Future Work", [
    "Potential Enhancements:",
    "- Web-based monitoring dashboard.",
    "- Centralized logging and tracing.",
    "- Auto-scaling worker infrastructure.",
    "- Complex multi-agent collaboration and routing.",
    "- Improved fault tolerance.",
    "- Full cloud deployment capability."
])

add_slide(prs, "17. Contributions", [
    "Team A: Packaging, Testing, Docs (Deepak, Jagadeesh, Keerthana)",
    "Team B: Repo Structure, APIs (Md Akmal Ali, Rohan Kumar)",
    "Team C: Orchestration, Pipeline, UI/Backend (Lokabhiram, Sasidhar, Bibek)",
    "Team D: Kafka Comms (Sai Sudhan, Sohan Mupparapu, Rohan Rathee)"
])

add_slide(prs, "18. Conclusion", [
    "The project successfully implements a Distributed Agentic AI Platform.",
    "Integrates modular design, distributed systems, and intelligent agents.",
    "Combines Kafka messaging with LLM-powered workflows.",
    "Proves scalable and flexible AI applications are viable.",
    "A strong foundation for real-world agentic systems.",
    "Repository:",
    "- https://github.com/lokabhiramchintada/IAS_Hack2.git"
])

prs.save("Agentic_AI_Platform_Presentation.pptx")
print("Presentation generated successfully!")
