// Runs once at start-up. patch-train runs the demo train, patch-train-prs watches for new pull requests.
import jenkins.model.Jenkins
import org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition
import org.jenkinsci.plugins.workflow.job.WorkflowJob

def j = Jenkins.get()
['patch-train': 'Jenkinsfile', 'patch-train-prs': 'Jenkinsfile.prs'].each { name, file ->
    if (j.getItem(name) == null) {
        def job = j.createProject(WorkflowJob, name)
        job.definition = new CpsFlowDefinition(new File("/opt/build-board/examples/train/jenkins/${file}").text, true)
        job.save()
        job.scheduleBuild2(0)
    }
}
