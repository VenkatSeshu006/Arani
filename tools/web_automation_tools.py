"""
Web Automation Tools for Arani

Enables:
- HTML form filling and submission
- Multi-step workflow coordination
- Session and cookie management
- Screenshot-based verification
- Error handling and recovery
"""

import logging
import re
import time
import json
from typing import Dict, List, Any, Optional, Callable
from pathlib import Path
from urllib.parse import urljoin, urlparse

logger = logging.getLogger(__name__)


class SessionManager:
    """Manage HTTP sessions with JSON-serialized cookies and authentication."""

    def __init__(self, allow_network: bool = False):
        """Initialize session manager."""
        try:
            import requests
            self.requests = requests
        except ImportError:
            raise ImportError("Install requests: pip install requests")

        self.allow_network = bool(allow_network)
        self.sessions: Dict[str, Any] = {}
        self.cookies_dir = (Path.home() / ".arani" / "sessions").resolve()
        self.cookies_dir.mkdir(parents=True, exist_ok=True)

    def _safe_cookie_path(self, session_name: str, filepath: Optional[str] = None) -> Path:
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", str(session_name or "session")).strip("._") or "session"
        if filepath:
            target = Path(filepath).resolve()
            try:
                target.relative_to(self.cookies_dir)
            except ValueError as exc:
                raise PermissionError("Session cookie path must stay inside Arani's session store.") from exc
            return target
        return (self.cookies_dir / f"{safe_name}.json").resolve()
    
    def create_session(
        self,
        session_name: str,
        base_url: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
        cookies: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Create a new session.
        
        Args:
            session_name: Unique session identifier
            base_url: Base URL for relative requests
            headers: Custom headers
            cookies: Initial cookies
            
        Returns:
            {"success": bool, "session_name": str}
        """
        try:
            session = self.requests.Session()
            
            if headers:
                session.headers.update(headers)
            
            if cookies:
                session.cookies.update(cookies)
            
            self.sessions[session_name] = {
                "session": session,
                "base_url": base_url or "",
                "created": time.time(),
                "request_count": 0,
                "last_response": None
            }
            
            logger.info(f"Session created: {session_name}")
            return {"success": True, "session_name": session_name}
        except Exception as e:
            logger.error(f"Create session failed: {e}")
            return {"success": False, "error": str(e)}
    
    def save_session(self, session_name: str, filepath: Optional[str] = None) -> Dict[str, Any]:
        """Save session cookies to JSON safely inside Arani's session directory."""
        try:
            if session_name not in self.sessions:
                return {"success": False, "error": f"Session '{session_name}' not found"}

            session_data = self.sessions[session_name]
            session = session_data["session"]
            target = self._safe_cookie_path(session_name, filepath)
            target.parent.mkdir(parents=True, exist_ok=True)

            cookies_payload = {str(k): str(v) for k, v in session.cookies.get_dict().items()}
            target.write_text(json.dumps(cookies_payload, indent=2), encoding="utf-8")

            return {"success": True, "filepath": str(target)}
        except Exception as e:
            logger.error(f"Save session failed: {e}")
            return {"success": False, "error": str(e)}

    def load_session(self, session_name: str, filepath: Optional[str] = None) -> Dict[str, Any]:
        """Load session cookies from JSON safely inside Arani's session directory."""
        try:
            target = self._safe_cookie_path(session_name, filepath)

            if not target.exists():
                return {"success": False, "error": f"Session file not found: {target}"}

            cookies = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(cookies, dict):
                return {"success": False, "error": "Invalid cookie store format"}

            session = self.requests.Session()
            session.cookies.update({str(k): str(v) for k, v in cookies.items()})

            self.sessions[session_name] = {
                "session": session,
                "base_url": "",
                "created": time.time(),
                "request_count": 0,
                "last_response": None
            }

            return {"success": True, "session_name": session_name}
        except Exception as e:
            logger.error(f"Load session failed: {e}")
            return {"success": False, "error": str(e)}
    
    def get_cookies(self, session_name: str) -> Dict[str, Any]:
        """Get session cookies."""
        try:
            if session_name not in self.sessions:
                return {"success": False, "error": f"Session '{session_name}' not found"}
            
            session = self.sessions[session_name]["session"]
            cookies = dict(session.cookies)
            
            return {"success": True, "cookies": cookies}
        except Exception as e:
            logger.error(f"Get cookies failed: {e}")
            return {"success": False, "error": str(e)}
    
    def set_headers(self, session_name: str, headers: Dict[str, str]) -> Dict[str, Any]:
        """Set custom headers for session."""
        try:
            if session_name not in self.sessions:
                return {"success": False, "error": f"Session '{session_name}' not found"}
            
            session = self.sessions[session_name]["session"]
            session.headers.update(headers)
            
            return {"success": True}
        except Exception as e:
            logger.error(f"Set headers failed: {e}")
            return {"success": False, "error": str(e)}


class HTMLFormFiller:
    """Fill and submit HTML forms."""
    
    def __init__(self, session_manager: SessionManager):
        """Initialize form filler."""
        try:
            from bs4 import BeautifulSoup
            self.BeautifulSoup = BeautifulSoup
        except ImportError:
            raise ImportError("Install beautifulsoup4: pip install beautifulsoup4")
        
        self.session_manager = session_manager
    
    def get_form_fields(self, html_content: str, form_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Extract form fields from HTML.
        
        Args:
            html_content: HTML page content
            form_id: Optional form ID to target specific form
            
        Returns:
            {
                "success": bool,
                "fields": [{
                    "name": str,
                    "type": str,
                    "value": str,
                    "options": list (for select/radio)
                }]
            }
        """
        try:
            soup = self.BeautifulSoup(html_content, "html.parser")
            
            # Find form(s)
            if form_id:
                forms = [soup.find("form", {"id": form_id})]
            else:
                forms = soup.find_all("form")
            
            fields = []
            
            for form in forms:
                if not form:
                    continue
                
                # Text, password, email inputs
                for inp in form.find_all("input"):
                    field_type = inp.get("type", "text").lower()
                    if field_type not in ["submit", "button", "hidden"]:
                        fields.append({
                            "name": inp.get("name", ""),
                            "type": field_type,
                            "value": inp.get("value", ""),
                            "placeholder": inp.get("placeholder", ""),
                            "required": inp.has_attr("required")
                        })
                
                # Textareas
                for textarea in form.find_all("textarea"):
                    fields.append({
                        "name": textarea.get("name", ""),
                        "type": "textarea",
                        "value": textarea.get_text(),
                        "placeholder": textarea.get("placeholder", ""),
                        "required": textarea.has_attr("required")
                    })
                
                # Selects
                for select in form.find_all("select"):
                    options = [opt.get_text() for opt in select.find_all("option")]
                    fields.append({
                        "name": select.get("name", ""),
                        "type": "select",
                        "options": options,
                        "required": select.has_attr("required")
                    })
                
                # Checkboxes
                for checkbox in form.find_all("input", {"type": "checkbox"}):
                    fields.append({
                        "name": checkbox.get("name", ""),
                        "type": "checkbox",
                        "value": checkbox.get("value", ""),
                        "checked": checkbox.has_attr("checked")
                    })
            
            return {"success": True, "fields": fields}
        except Exception as e:
            logger.error(f"Get form fields failed: {e}")
            return {"success": False, "error": str(e)}
    
    def fill_form(
        self,
        session_name: str,
        url: str,
        form_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Fill form fields with data.
        
        Args:
            session_name: Session to use
            url: URL to post to
            form_data: Dictionary of field_name: value
            
        Returns:
            {
                "success": bool,
                "status_code": int,
                "response": str
            }
        """
        try:
            if session_name not in self.session_manager.sessions:
                return {"success": False, "error": f"Session '{session_name}' not found"}
            
            session_data = self.session_manager.sessions[session_name]
            session = session_data["session"]
            base_url = session_data.get("base_url", "")
            
            # Resolve URL
            if base_url and not url.startswith("http"):
                url = urljoin(base_url, url)

            if not getattr(self.session_manager, "allow_network", False):
                return {"success": False, "error": "Network form submission is disabled (security.allow_network=false)."}

            from tools.web_intelligence import WebIntelligence
            safety = WebIntelligence().inspect_url_safety(url)
            if not safety.get("safe", False):
                return {"success": False, "error": safety.get("reason", "Target URL blocked by Arani SSRF policy.")}

            # Submit form
            response = session.post(url, data=form_data, timeout=15)
            session_data["request_count"] += 1
            session_data["last_response"] = response
            
            logger.info(f"Form submitted: {url} (Status: {response.status_code})")
            
            return {
                "success": response.status_code < 400,
                "status_code": response.status_code,
                "url": response.url,
                "content_length": len(response.content)
            }
        except Exception as e:
            logger.error(f"Fill form failed: {e}")
            return {"success": False, "error": str(e)}


class WorkflowOrchestrator:
    """Coordinate multi-step web automation workflows."""
    
    def __init__(self, session_manager: SessionManager):
        """Initialize workflow orchestrator."""
        self.session_manager = session_manager
        self.workflows: Dict[str, List[Dict]] = {}
    
    def create_workflow(self, workflow_name: str, steps: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Create a workflow.
        
        Args:
            workflow_name: Unique workflow identifier
            steps: List of step definitions
            
        Returns:
            {"success": bool, "workflow_name": str, "step_count": int}
        """
        try:
            self.workflows[workflow_name] = steps
            logger.info(f"Workflow created: {workflow_name} ({len(steps)} steps)")
            
            return {
                "success": True,
                "workflow_name": workflow_name,
                "step_count": len(steps)
            }
        except Exception as e:
            logger.error(f"Create workflow failed: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_workflow(
        self,
        workflow_name: str,
        session_name: str,
        step_callback: Optional[Callable] = None
    ) -> Dict[str, Any]:
        """
        Execute a workflow.
        
        Args:
            workflow_name: Workflow to execute
            session_name: Session to use
            step_callback: Optional callback for each step
            
        Returns:
            {
                "success": bool,
                "steps_completed": int,
                "results": [...]
            }
        """
        try:
            if workflow_name not in self.workflows:
                return {"success": False, "error": f"Workflow '{workflow_name}' not found"}
            
            steps = self.workflows[workflow_name]
            results = []
            
            for idx, step in enumerate(steps):
                try:
                    step_type = step.get("type")
                    
                    if step_callback:
                        step_callback({
                            "step": idx + 1,
                            "total": len(steps),
                            "type": step_type
                        })
                    
                    # Execute step based on type
                    if step_type == "navigate":
                        result = self._step_navigate(session_name, step)
                    elif step_type == "fill_form":
                        result = self._step_fill_form(session_name, step)
                    elif step_type == "wait":
                        result = self._step_wait(step)
                    elif step_type == "extract":
                        result = self._step_extract(session_name, step)
                    else:
                        result = {"success": False, "error": f"Unknown step type: {step_type}"}
                    
                    results.append(result)
                    
                    if not result.get("success"):
                        logger.warning(f"Step {idx + 1} failed: {result.get('error')}")
                        break
                    
                    time.sleep(step.get("delay", 0.5))
                
                except Exception as e:
                    logger.error(f"Step {idx + 1} error: {e}")
                    results.append({"success": False, "error": str(e)})
                    break
            
            return {
                "success": all(r.get("success") for r in results),
                "steps_completed": len([r for r in results if r.get("success")]),
                "total_steps": len(steps),
                "results": results
            }
        except Exception as e:
            logger.error(f"Execute workflow failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _step_navigate(self, session_name: str, step: Dict) -> Dict[str, Any]:
        """Navigate to URL."""
        try:
            session_data = self.session_manager.sessions[session_name]
            session = session_data["session"]
            
            url = step.get("url", "")
            response = session.get(url)
            session_data["request_count"] += 1
            session_data["last_response"] = response
            
            return {
                "success": response.status_code < 400,
                "status_code": response.status_code,
                "url": response.url
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _step_fill_form(self, session_name: str, step: Dict) -> Dict[str, Any]:
        """Fill and submit form."""
        try:
            session_data = self.session_manager.sessions[session_name]
            session = session_data["session"]
            
            url = step.get("url", "")
            form_data = step.get("data", {})
            
            response = session.post(url, data=form_data)
            session_data["request_count"] += 1
            session_data["last_response"] = response
            
            return {
                "success": response.status_code < 400,
                "status_code": response.status_code,
                "url": response.url
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _step_wait(self, step: Dict) -> Dict[str, Any]:
        """Wait for specified duration."""
        try:
            duration = step.get("duration", 1)
            time.sleep(duration)
            return {"success": True, "waited": duration}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _step_extract(self, session_name: str, step: Dict) -> Dict[str, Any]:
        """Extract data from response."""
        try:
            session_data = self.session_manager.sessions[session_name]
            response = session_data.get("last_response")
            
            if not response:
                return {"success": False, "error": "No response to extract from"}
            
            selector = step.get("selector", "")
            
            # Simple CSS selector extraction
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(response.content, "html.parser")
                elements = soup.select(selector)
                data = [el.get_text() for el in elements]
                
                return {"success": True, "data": data}
            except Exception:
                return {"success": False, "error": "Failed to parse response"}
        
        except Exception as e:
            return {"success": False, "error": str(e)}


class ScreenshotVerification:
    """Verify actions using screenshot comparison."""
    
    def __init__(self):
        """Initialize screenshot verification."""
        pass
    
    def capture_before_after(
        self,
        action_func: Callable,
        session_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Capture screenshots before and after action.
        
        Args:
            action_func: Function to execute
            session_name: Optional session identifier
            
        Returns:
            {
                "success": bool,
                "before": str (base64),
                "after": str (base64),
                "changed": bool
            }
        """
        try:
            from tools.desktop_tools import ScreenshotCapture
            capture = ScreenshotCapture()
            
            # Before screenshot
            before_result = capture.capture()
            if not before_result.get("success"):
                return {"success": False, "error": "Failed to capture before screenshot"}
            
            # Execute action
            try:
                action_result = action_func()
            except Exception as e:
                return {"success": False, "error": f"Action failed: {str(e)}"}
            
            # After screenshot
            time.sleep(1)  # Wait for UI to update
            after_result = capture.capture()
            if not after_result.get("success"):
                return {"success": False, "error": "Failed to capture after screenshot"}
            
            # Compare
            changed = before_result.get("base64") != after_result.get("base64")
            
            return {
                "success": True,
                "before": before_result.get("base64"),
                "after": after_result.get("base64"),
                "changed": changed,
                "action_result": action_result
            }
        except Exception as e:
            logger.error(f"Capture before/after failed: {e}")
            return {"success": False, "error": str(e)}
    
    def compare_screenshots(
        self,
        image1_base64: str,
        image2_base64: str,
        threshold: float = 0.95
    ) -> Dict[str, Any]:
        """
        Compare two screenshots.
        
        Args:
            image1_base64: First image (base64)
            image2_base64: Second image (base64)
            threshold: Similarity threshold (0-1)
            
        Returns:
            {
                "success": bool,
                "similarity": float,
                "identical": bool
            }
        """
        try:
            # Simple comparison: check if they're identical
            identical = image1_base64 == image2_base64
            similarity = 1.0 if identical else 0.0
            
            return {
                "success": True,
                "identical": identical,
                "similarity": similarity,
                "passed": similarity >= threshold
            }
        except Exception as e:
            logger.error(f"Compare screenshots failed: {e}")
            return {"success": False, "error": str(e)}


class ErrorHandler:
    """Handle errors and implement recovery strategies."""
    
    @staticmethod
    def retry_with_backoff(
        func: Callable,
        max_retries: int = 3,
        backoff_factor: float = 1.0
    ) -> Dict[str, Any]:
        """
        Retry function with exponential backoff.
        
        Args:
            func: Function to retry
            max_retries: Maximum retry attempts
            backoff_factor: Backoff multiplier
            
        Returns:
            {
                "success": bool,
                "result": any,
                "retries": int,
                "error": str (if failed)
            }
        """
        last_error = None
        
        for attempt in range(max_retries):
            try:
                result = func()
                if isinstance(result, dict) and result.get("success") is False:
                    last_error = result.get("error")
                    wait_time = (backoff_factor ** attempt)
                    logger.warning(f"Attempt {attempt + 1} failed, retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                
                return {
                    "success": True,
                    "result": result,
                    "retries": attempt
                }
            except Exception as e:
                last_error = str(e)
                wait_time = (backoff_factor ** attempt)
                logger.warning(f"Attempt {attempt + 1} error: {e}, retrying in {wait_time}s...")
                time.sleep(wait_time)
        
        return {
            "success": False,
            "error": last_error or "Max retries exceeded",
            "retries": max_retries
        }
    
    @staticmethod
    def handle_timeout(
        func: Callable,
        timeout_seconds: int = 30,
        on_timeout: Optional[Callable] = None
    ) -> Dict[str, Any]:
        """
        Execute function with timeout.
        
        Args:
            func: Function to execute
            timeout_seconds: Timeout in seconds
            on_timeout: Optional callback if timeout occurs
            
        Returns:
            {
                "success": bool,
                "result": any,
                "timed_out": bool
            }
        """
        import threading
        
        result = {"success": False, "timed_out": False}
        
        def target():
            try:
                result["result"] = func()
                result["success"] = True
            except Exception as e:
                result["error"] = str(e)
        
        thread = threading.Thread(target=target)
        thread.daemon = True
        thread.start()
        thread.join(timeout=timeout_seconds)
        
        if thread.is_alive():
            result["timed_out"] = True
            if on_timeout:
                on_timeout()
            logger.error(f"Function timed out after {timeout_seconds}s")
        
        return result
    
    @staticmethod
    def handle_network_error(
        error: Exception,
        retry_count: int = 0
    ) -> Dict[str, Any]:
        """
        Handle network errors.
        
        Args:
            error: The network error
            retry_count: Current retry count
            
        Returns:
            {
                "success": bool,
                "action": str,
                "message": str
            }
        """
        error_str = str(error).lower()
        
        if "timeout" in error_str:
            action = "retry" if retry_count < 3 else "fail"
            return {
                "success": False,
                "action": action,
                "message": "Connection timeout - server not responding"
            }
        elif "connection refused" in error_str:
            return {
                "success": False,
                "action": "fail",
                "message": "Connection refused - server may be offline"
            }
        elif "dns" in error_str:
            return {
                "success": False,
                "action": "fail",
                "message": "DNS resolution failed"
            }
        else:
            return {
                "success": False,
                "action": "retry" if retry_count < 2 else "fail",
                "message": str(error)
            }


# Public API for tool registration
def get_web_automation_tools(allow_network: bool = False):
    """Return web automation tools for registration."""
    session_mgr = SessionManager(allow_network=allow_network)
    form_filler = HTMLFormFiller(session_mgr)
    workflow_orch = WorkflowOrchestrator(session_mgr)
    screenshot_verify = ScreenshotVerification()
    error_handler = ErrorHandler()
    
    return {
        # Session management
        "create_session": {
            "function": session_mgr.create_session,
            "description": "Create a new HTTP session with optional base URL and headers.",
        },
        "save_session": {
            "function": session_mgr.save_session,
            "description": "Save session cookies to file.",
        },
        "load_session": {
            "function": session_mgr.load_session,
            "description": "Load session cookies from file.",
        },
        "get_cookies": {
            "function": session_mgr.get_cookies,
            "description": "Get all cookies from a session.",
        },
        "set_headers": {
            "function": session_mgr.set_headers,
            "description": "Set custom headers for a session.",
        },
        
        # Form filling
        "get_form_fields": {
            "function": form_filler.get_form_fields,
            "description": "Extract form fields from HTML content.",
        },
        "fill_form": {
            "function": form_filler.fill_form,
            "description": "Fill and submit an HTML form.",
        },
        
        # Workflow orchestration
        "create_workflow": {
            "function": workflow_orch.create_workflow,
            "description": "Create a multi-step automation workflow.",
        },
        "execute_workflow": {
            "function": workflow_orch.execute_workflow,
            "description": "Execute a defined workflow.",
        },
        
        # Screenshot verification
        "capture_before_after": {
            "function": screenshot_verify.capture_before_after,
            "description": "Capture screenshots before and after action.",
        },
        "compare_screenshots": {
            "function": screenshot_verify.compare_screenshots,
            "description": "Compare two screenshots for similarity.",
        },
        
        # Error handling
        "retry_with_backoff": {
            "function": error_handler.retry_with_backoff,
            "description": "Retry function with exponential backoff.",
        },
        "handle_timeout": {
            "function": error_handler.handle_timeout,
            "description": "Execute function with timeout.",
        },
        "handle_network_error": {
            "function": error_handler.handle_network_error,
            "description": "Handle network errors intelligently.",
        },
    }
