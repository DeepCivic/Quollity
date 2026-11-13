Updated peer review: Model Engineering, Training and Evaluation Capability
Suitable to commence
Architecture direction endorsed
Some design decisions remain provisional

With those clarifications, I would be considerably more comfortable endorsing the proposed architecture as an initial implementation baseline.

I think my previous review placed too much emphasis on resolving every methodological and operational detail before implementation. That isn't necessary, and it risks turning a deliberately evolvable engineering capability into an over-specified platform project.

There are three things I would now make explicit:
1. This is an initial architecture, not a finished platform specification. It needs to establish sound foundations and capture sufficient evidence. The detailed experimental methodology can mature through actual use.
2. MCP/tool-use evaluation is the primary initial research objective. Inspect AI is a sensible starting point, not an irrevocable technology choice. Additional evaluation tooling should be introduced when a demonstrated gap justifies it.
3. The OSS components are intended to be forked and independently evolved. The objective is not to preserve strict compatibility with parent projects indefinitely. It is to retain useful OSS foundations while allowing substantial customisation.
That third point is particularly important. It changes how I would assess the technology selection and maintenance strategy.

My revised conclusion is:

I would start building this architecture. I would make a small number of foundational adjustments now, document some provisional decisions, and deliberately leave the rest to be informed by implementation and experimental results.

1. Architecture assessment
The overall architecture is sound.
Recommended initial architecture
Custom engineering surface

React · shadcn/ui · FastAPI BFF

Runs · Models · Evaluation · Quantisation · Performance


MLflow — central experimental record

Experiments · Runs · Logged Models · Traces · Metrics · Artefacts


Training

PyTorch · Transformers · TRL · PEFT


Evaluation

Inspect AI · inspect-mlflow · LM Eval Harness


Quantisation

LLM Compressor · llama.cpp


Performance

GenAI-Perf · hardware measurements


Data quality

Argilla · Hugging Face Datasets


Provenance

DCV · versioned datasets and decisions



Conceptual architecture; individual integrations can evolve without changing the central evidence model.
I would retain the existing technology selections.

There is no compelling reason to introduce another orchestration platform, experiment tracker, model registry or general-purpose data platform at this stage.

The architecture has a clear organising principle: MLflow provides a common experimental record, while specialised tools perform their respective jobs.

That is a good foundation.
2. Forking strategy — an important architectural consideration
Your clarification about decoupling forks from parent projects changes my assessment of the OSS selection.

I would not treat the forks as conventional extensions that must remain easy to merge upstream.

Instead, I would treat them as independently maintained engineering products that inherit useful foundations from their parent projects.

This is a legitimate approach, particularly where the intended application requires more extensive customisation than an upstream project's maintainers would reasonably accommodate.

There are, however, a few things worth establishing.
Recommended fork principles
Principle	Initial approach
Independence	Forks own their implementation and release lifecycle
Upstream provenance	Record original repository, commit and fork point
Customisation	Allow substantial changes to architecture and behaviour
Dependencies	Pin versions and maintain dependency records
Security	Continue monitoring upstream advisories and relevant dependencies
Licensing	Preserve applicable copyright, licence and attribution obligations
Reproducibility	Record the exact fork commit used in every experiment
Upstream changes	Cherry-pick or selectively incorporate useful fixes

The important distinction is that decoupling does not mean abandoning upstream awareness.

I would not build elaborate upstream synchronisation mechanisms. That would undermine the point of the exercise.

Instead, maintain a lightweight record of:
- Parent repository and original licence.
- Fork origin commit.
- Current fork commit.
- Material architectural changes.
- Security fixes incorporated or outstanding.
This is particularly relevant to MLflow, Inspect AI and any components that become deeply integrated into your custom workflows.
One additional recommendation
Keep the custom integration code outside the fork wherever practical.

For example:
- Custom MLflow integrations can live in your own engineering repository.
- Your evaluation tasks and scorers should be independently maintained.
- Your BFF should remain your own application.
- Your model and dataset conventions should not be embedded unnecessarily into upstream frameworks.
This gives you two forms of freedom: the ability to modify a parent project extensively, and the ability to replace it later without rebuilding the entire platform.

There is no need to make every component a fork. Fork when there is a genuine reason to own the implementation.
3. MCP/tool-use evaluation — retain Inspect AI as the starting point
This is where I would be particularly deliberate.

I agree that MCP/tool-use evaluation deserves priority over general-purpose LLM benchmarking. The objective isn't simply to establish whether a model can answer questions. It is to establish whether a model can reliably use tools to accomplish tasks.

Inspect AI is a credible initial choice.

I would not, however, make the initial architecture dependent on Inspect AI being sufficient for every evaluation requirement.
Initial evaluation capabilities
I would establish the following evaluation dimensions:
Dimension	What you want to establish
Tool discovery	Can the model identify relevant tools?
Tool selection	Does it select the appropriate tool?
Argument construction	Does it construct valid and appropriate arguments?
Execution	Can it correctly interpret tool responses?
Task completion	Does it actually achieve the requested outcome?
Multi-step reasoning	Can it coordinate multiple tool calls?
Error recovery	Can it recover from failures and unexpected responses?
Abstention	Does it recognise when it cannot complete a task?
Generalisation	Can it work with unfamiliar tools and schemas?
Safety	Does it respect permissions and avoid unauthorised actions?

These dimensions give you a useful initial benchmark framework without requiring an elaborate evaluation platform.
My recommended tooling approach
Inspect AI
Start here

Primary evaluation framework. Develop custom tasks, scorers, tool environments and evaluation suites.

inspect-mlflow

Initial integration for recording evaluation results and traces in the central experimental record.


LM Evaluation Harness

Retain for general model capability benchmarks. It complements rather than replaces MCP-specific evaluation.


Additional evaluation tooling

Introduce only when a specific requirement cannot be adequately addressed by the existing stack.


I would also avoid prematurely deciding that one framework must own every evaluation.

For example, you may eventually find that you need separate approaches for:
- Tool-call correctness.
- Agent trajectory evaluation.
- End-to-end task completion.
- Adversarial tool-use testing.
- Performance under realistic workloads.
That is perfectly acceptable. MLflow provides the common experimental record, so different evaluation engines can contribute comparable evidence without requiring them to share an implementation.
One thing I would establish immediately
Define a consistent evaluation result contract.

Regardless of which framework executes an evaluation, it should produce enough information to record:
- Model and configuration identity.
- Dataset and test-case identity.
- Tool registry and schema revisions.
- Evaluation framework and version.
- Scorer and scoring version.
- Per-sample results.
- Execution traces.
- Failure classifications.
- Aggregate results and uncertainty.
This is a more important architectural commitment than choosing the perfect evaluation framework today.

My recommendation: build the first MCP benchmark suite in Inspect AI, use it against real and controlled tool environments, and let the limitations of that experience determine whether you need additional tools.
4. Evidence and provenance — establish the foundations, don't over-engineer
I would retain the original principle:
- MLflow is the central experimental record.
- DCV establishes dataset provenance.
- Argilla supports inspection and annotation.
- Model artefacts and evaluation results are linked to their originating experiments.
I would make one clarification to avoid unnecessary architectural complexity.

MLflow doesn't have to physically own every underlying object. It needs to retain the authoritative experimental record and references to the source artefacts.

For the initial implementation, I would establish four rules.

1. Every dataset revision must be identifiable and retrievable.

DCV commit hashes, source provenance, transformation definitions and annotation revisions should allow you to establish exactly what entered an experiment.

2. Every model configuration must have explicit lineage.

Distinguish the original model, fine-tuned model and quantised derivatives. Each should have an identifiable artefact and relationship to its parent.

3. Every experiment must capture its execution conditions.

Code revision, dependencies, configuration, model revision, hardware and runtime versions.

4. Every evaluation must retain sample-level evidence.

Aggregate scores alone are insufficient. Preserve the results and traces needed to investigate why a model succeeded or failed.

I would resolve the Argilla/DCV export and adjudication lifecycle during the first data-quality implementation, rather than making it a prerequisite for the initial MLflow experiments.
5. Training and quantisation — the initial selections are appropriate
I don't recommend changing the training stack.

PyTorch, Transformers, TRL and PEFT are a sensible combination for the intended fine-tuning experiments.

Likewise, I would retain LLM Compressor and llama.cpp.

The distinction I would make is between experimental flexibility and measurement validity.

You should be able to experiment with different:
- Fine-tuning approaches.
- Adapter configurations.
- Training datasets.
- Calibration approaches.
- Quantisation methods.
- Precision formats.
- Inference runtimes.
But the results must remain traceable to the exact configuration used.
Quantisation
Given the research direction, I would prioritise:
1. Establish a baseline model and benchmark.
2. Establish a reduced-precision reference where appropriate.
3. Experiment with INT8 and INT4 approaches.
4. Compare generic and MCP-distribution calibration.
5. Measure task-performance degradation.
6. Measure actual resource and energy benefits.
I would not try to exhaustively benchmark every available quantisation method immediately.

The objective is to identify whether you can reduce computational and energy costs while protecting existing benchmark performance.

This is an experimental question, not a reason to build a comprehensive quantisation catalogue before you start.
Performance and energy
I would expand the original GenAI-Perf workstream to include energy measurement from the beginning, even if the instrumentation initially has limitations.

The minimum useful measures are:
Metric	Purpose
Task success rate	Quality
TTFT	Responsiveness
Inter-token latency	Generation speed
Throughput	Processing capacity
P95 latency	Behaviour under load
Peak memory	Resource requirements
Joules per generated token	Generation efficiency
Joules per successful task	End-to-end efficiency

The last measure is particularly important for tool-use models.

A model that uses more tokens, retries more often or makes unnecessary tool calls may consume more energy per completed task, even if its raw generation speed is better.

6. What I would defer
I would explicitly avoid turning the following into initial implementation requirements:
Area	What can wait
Evaluation	Multiple competing evaluation frameworks
Statistics	Sophisticated multi-model statistical analysis infrastructure
Training	Bit-for-bit reproducibility across different hardware
Quantisation	Exhaustive precision and method coverage
Performance	Large-scale distributed benchmarking
Surface	Comprehensive dashboard and reporting functionality
Fork maintenance	Automated upstream synchronisation
Governance	Complex approval and promotion workflows

This doesn't mean ignoring these considerations.

It means capturing enough information now that they can be introduced without invalidating previous work.
7. Revised implementation sequence
I would slightly adjust the original rollout to get an end-to-end experimental capability working sooner.
Phase	Implementation	Outcome
1	MLflow + training integration + DCV provenance	Reproducible training records
2	Inspect AI + custom MCP tasks + inspect-mlflow	First task-specific benchmark
3	Logged Model lineage + baseline comparisons	Comparable model configurations
4	Argilla + dataset quality controls	Managed data inspection and adjudication
5	Quantisation experiments	Quality versus compression evidence
6	GenAI-Perf + energy instrumentation	Performance and efficiency comparisons
7	FastAPI + React/shadcn surface	Unified engineering interface
8	Additional evaluation tools, as justified	Extended benchmark capability
9	Annotation write-back and advanced reporting	Improved evidence workflows

The main adjustment is moving the custom surface later.

I would initially use MLflow's own interface and the evaluation framework's existing reporting capabilities. Build the custom interface when the actual workflows become clear.

There is little value in designing pages around experimental processes you haven't yet used.
8. Initial architecture decisions versus decisions to revisit
I think this is the most useful way to manage the uncertainty.
Commit to these architectural decisions
Establish now
- MLflow as the central experimental record.
- DCV as the dataset provenance mechanism.
- Specialised OSS tools for training, evaluation, quantisation and performance.
- MCP/tool-use evaluation as the initial primary benchmark.
- Inspect AI as the initial evaluation framework.
- Independently maintained forks where customisation warrants them.
- Versioned model, dataset, code and tool configurations.
- Preservation of per-sample evidence.

Keep these implementation decisions flexible
Validate through use
- Whether Inspect AI covers all benchmark requirements.
- Whether additional evaluation frameworks are justified.
- Whether the MLflow data model needs custom extensions.
- The precise Argilla/DCV integration.
- Which quantisation methods deliver meaningful benefits.
- Which hardware and inference runtimes become primary targets.
- The extent of customisation required in each fork.
- The eventual surface and reporting requirements.

9. Final assessment
I would now rate the architecture as follows:
Assessment area	Verdict
Architectural direction	Endorsed
OSS stack	Suitable
Experimental record	Sound foundation
Dataset provenance	Sound foundation
MCP evaluation	Good starting point
Forking strategy	Viable
Statistical methodology	Evolve during implementation
Energy measurement	Needs early development
Custom interface	Defer

My recommendation is to proceed with the original architecture, incorporating the relatively small changes above.

I would not introduce more platforms at this point.

The architecture already has the necessary functional coverage to start doing meaningful work:
- Train models.
- Inspect and improve training data.
- Evaluate model capability.
- Measure tool-use reliability.
- Experiment with quantisation.
- Compare performance and energy consumption.
- Preserve the evidence necessary to defend the results.
The most important thing is that you can start with a relatively small experiment and progressively increase the sophistication of the engineering process without having to replace its foundations.

I would consider the architecture sufficiently mature to move into repository creation and initial implementation.

The first meaningful milestone should be a complete experiment: one base model, one controlled training or fine-tuning configuration, one DCV-versioned dataset, one MCP evaluation suite, and a recorded baseline in MLflow.

Once that works end to end, you have demonstrated the core architecture rather than merely assembled a collection of promising OSS projects.