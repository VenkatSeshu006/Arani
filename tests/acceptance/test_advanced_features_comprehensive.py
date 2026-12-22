"""
Comprehensive Test Suite for Advanced Features

Tests all 36 tool functions across 3 modules:
- Advanced Desktop Automation (11 functions)
- Document Generation (11 functions)
- Web Automation (14 functions)

Coverage: Unit tests, integration tests, error scenarios
"""

import pytest
import tempfile
from pathlib import Path
from typing import Dict, Any


# ============================================================================
# ADVANCED DESKTOP AUTOMATION TESTS (11 functions)
# ============================================================================

class TestAdvancedDesktopTools:
    """Test advanced desktop automation tools."""
    
    @pytest.fixture
    def window_manager(self):
        """Create WindowManager instance."""
        from tools.advanced_desktop_tools import WindowManager
        return WindowManager()
    
    @pytest.fixture
    def app_launcher(self):
        """Create ApplicationLauncher instance."""
        from tools.advanced_desktop_tools import ApplicationLauncher
        return ApplicationLauncher()
    
    @pytest.fixture
    def screenshot_tool(self):
        """Create ActiveWindowScreenshot instance."""
        from tools.advanced_desktop_tools import ActiveWindowScreenshot
        return ActiveWindowScreenshot()
    
    @pytest.fixture
    def element_recognizer(self):
        """Create VisualElementRecognition instance."""
        from tools.advanced_desktop_tools import VisualElementRecognition
        return VisualElementRecognition()
    
    # WindowManager Tests
    def test_get_active_window(self, window_manager):
        """Test getting active window info."""
        result = window_manager.get_active_window()
        
        assert isinstance(result, dict)
        assert "success" in result
    
    def test_focus_window_nonexistent(self, window_manager):
        """Test focusing nonexistent window."""
        result = window_manager.focus_window("NonExistentWindow_XYZ")
        
        assert isinstance(result, dict)
        # May succeed or fail depending on system, but should handle gracefully
        assert "success" in result
    
    def test_minimize_window(self, window_manager):
        """Test minimizing window."""
        result = window_manager.minimize_window()
        
        assert isinstance(result, dict)
        assert "success" in result
    
    def test_maximize_window(self, window_manager):
        """Test maximizing window."""
        result = window_manager.maximize_window()
        
        assert isinstance(result, dict)
        assert "success" in result
    
    def test_resize_window(self, window_manager):
        """Test resizing window."""
        result = window_manager.resize_window(width=800, height=600)
        
        assert isinstance(result, dict)
        assert "success" in result
    
    def test_get_all_windows(self, window_manager):
        """Test getting all windows."""
        result = window_manager.get_all_windows()
        
        assert isinstance(result, dict)
        assert "success" in result
        if result.get("success"):
            assert isinstance(result.get("windows", []), list)
    
    # ApplicationLauncher Tests
    def test_launch_application(self, app_launcher):
        """Test launching application and cleaning up its process."""
        result = app_launcher.launch_application("notepad")
        try:
            assert isinstance(result, dict)
            # May succeed or fail depending on system state
            assert "success" in result
            if result.get("success"):
                assert "pid" in result
        finally:
            if isinstance(result, dict) and result.get("success") and result.get("pid"):
                app_launcher.close_application_by_pid(pid=result["pid"])
    
    def test_close_application_by_pid(self, app_launcher):
        """Test closing application by PID."""
        result = app_launcher.close_application_by_pid(pid=99999)
        
        assert isinstance(result, dict)
        assert "success" in result
    
    def test_get_running_processes(self, app_launcher):
        """Test getting running processes."""
        result = app_launcher.get_running_processes()
        
        assert isinstance(result, dict)
        assert "success" in result
        if result.get("success"):
            assert isinstance(result.get("processes", []), list)
    
    # ActiveWindowScreenshot Tests
    def test_capture_active_window(self, screenshot_tool):
        """Test capturing active window."""
        result = screenshot_tool.capture_active_window()
        
        assert isinstance(result, dict)
        assert "success" in result
    
    # VisualElementRecognition Tests
    def test_recognize_ui_element(self, element_recognizer):
        """Test recognizing UI element."""
        result = element_recognizer.recognize_ui_element(
            description="button",
            confidence_threshold=0.7
        )
        
        assert isinstance(result, dict)
        assert "success" in result


# ============================================================================
# DOCUMENT GENERATION TESTS (11 functions)
# ============================================================================

class TestDocumentGenerationTools:
    """Test document generation tools."""
    
    @pytest.fixture
    def ppt_generator(self):
        """Create PowerPointGenerator instance."""
        from tools.document_generation_tools import PowerPointGenerator
        return PowerPointGenerator()
    
    @pytest.fixture
    def excel_generator(self):
        """Create ExcelGenerator instance."""
        from tools.document_generation_tools import ExcelGenerator
        return ExcelGenerator()
    
    @pytest.fixture
    def temp_dir(self):
        """Create temporary directory for output files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield tmpdir
    
    # PowerPoint Tests
    def test_create_presentation(self, ppt_generator):
        """Test creating presentation."""
        result = ppt_generator.create_presentation()
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_title_slide(self, ppt_generator):
        """Test adding title slide."""
        ppt_generator.create_presentation()
        result = ppt_generator.add_title_slide(
            title="Test Presentation",
            subtitle="Testing"
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_text_slide(self, ppt_generator):
        """Test adding text slide."""
        ppt_generator.create_presentation()
        result = ppt_generator.add_text_slide(
            title="Slide 1",
            bullets=["Point 1", "Point 2"]
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_chart_slide(self, ppt_generator):
        """Test adding chart slide."""
        ppt_generator.create_presentation()
        result = ppt_generator.add_chart_slide(
            title="Chart",
            chart_type="bar",
            data={"Series": [1, 2, 3]}
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_save_presentation(self, ppt_generator, temp_dir):
        """Test saving presentation."""
        ppt_generator.create_presentation()
        ppt_generator.add_title_slide("Test")
        
        filepath = Path(temp_dir) / "test.pptx"
        result = ppt_generator.save_presentation(str(filepath))
        
        assert isinstance(result, dict)
        assert result.get("success") is True
        assert filepath.exists()
    
    # Excel Tests
    def test_create_workbook(self, excel_generator):
        """Test creating workbook."""
        result = excel_generator.create_workbook()
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_sheet(self, excel_generator):
        """Test adding sheet."""
        excel_generator.create_workbook()
        result = excel_generator.add_sheet(sheet_name="Data")
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_data(self, excel_generator):
        """Test adding data."""
        excel_generator.create_workbook()
        excel_generator.add_sheet("Data")
        
        result = excel_generator.add_data(
            sheet_name="Data",
            data=[[1, 2, 3], [4, 5, 6]]
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_add_formula(self, excel_generator):
        """Test adding formula."""
        excel_generator.create_workbook()
        excel_generator.add_sheet("Data")
        
        result = excel_generator.add_formula(
            sheet_name="Data",
            cell="A3",
            formula="=SUM(A1:A2)"
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_format_cells(self, excel_generator):
        """Test formatting cells."""
        excel_generator.create_workbook()
        excel_generator.add_sheet("Data")
        
        result = excel_generator.format_cells(
            sheet_name="Data",
            cell_range="A1:C3",
            formatting={"bold": True}
        )
        
        assert isinstance(result, dict)
        assert result.get("success") is True
    
    def test_save_workbook(self, excel_generator, temp_dir):
        """Test saving workbook."""
        excel_generator.create_workbook()
        excel_generator.add_sheet("Data")
        
        filepath = Path(temp_dir) / "test.xlsx"
        result = excel_generator.save_workbook(str(filepath))
        
        assert isinstance(result, dict)
        assert result.get("success") is True
        assert filepath.exists()


# ============================================================================
# WEB AUTOMATION TESTS (14 functions)
# ============================================================================

class TestWebAutomationTools:
    """Test web automation tools."""
    
    @pytest.fixture
    def session_manager(self, tmp_path, monkeypatch):
        """Create SessionManager instance."""
        from pathlib import Path
        from tools.web_automation_tools import SessionManager
        monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
        return SessionManager()
    
    @pytest.fixture
    def form_filler(self, session_manager):
        """Create HTMLFormFiller instance."""
        from tools.web_automation_tools import HTMLFormFiller
        return HTMLFormFiller(session_manager)
    
    @pytest.fixture
    def workflow_orchestrator(self, session_manager):
        """Create WorkflowOrchestrator instance."""
        from tools.web_automation_tools import WorkflowOrchestrator
        return WorkflowOrchestrator(session_manager)
    
    @pytest.fixture
    def screenshot_verify(self):
        """Create ScreenshotVerification instance."""
        from tools.web_automation_tools import ScreenshotVerification
        return ScreenshotVerification()
    
    @pytest.fixture
    def error_handler(self):
        """Create ErrorHandler instance."""
        from tools.web_automation_tools import ErrorHandler
        return ErrorHandler()
    
    # SessionManager Tests
    def test_create_session(self, session_manager):
        """Test creating session."""
        result = session_manager.create_session(
            "test_session",
            base_url="https://example.com"
        )
        
        assert result.get("success") is True
        assert result.get("session_name") == "test_session"
    
    def test_save_session(self, session_manager):
        """Test saving session."""
        session_manager.create_session("test_session")
        result = session_manager.save_session("test_session")
        
        assert result.get("success") is True
        assert "filepath" in result
    
    def test_load_session(self, session_manager):
        """Test loading session."""
        session_manager.create_session("test_session")
        session_manager.save_session("test_session")
        
        result = session_manager.load_session("test_session")
        
        assert result.get("success") is True
    
    def test_get_cookies(self, session_manager):
        """Test getting cookies."""
        session_manager.create_session("test_session")
        result = session_manager.get_cookies("test_session")
        
        assert result.get("success") is True
        assert isinstance(result.get("cookies"), dict)
    
    def test_set_headers(self, session_manager):
        """Test setting headers."""
        session_manager.create_session("test_session")
        result = session_manager.set_headers(
            "test_session",
            {"User-Agent": "TestAgent"}
        )
        
        assert result.get("success") is True
    
    # HTMLFormFiller Tests
    def test_get_form_fields(self, form_filler):
        """Test extracting form fields."""
        html = """
        <form>
            <input type="text" name="username" placeholder="Username"/>
            <input type="password" name="password" placeholder="Password"/>
            <button type="submit">Login</button>
        </form>
        """
        
        result = form_filler.get_form_fields(html)
        
        assert result.get("success") is True
        assert isinstance(result.get("fields", []), list)
    
    def test_fill_form_contract(self, form_filler, session_manager):
        """Test form filling contract."""
        session_manager.create_session("test", base_url="https://httpbin.org")
        
        # This will execute but may fail due to test environment
        result = form_filler.fill_form(
            "test",
            "https://httpbin.org/post",
            {"test": "value"}
        )
        
        assert isinstance(result, dict)
        assert "success" in result
    
    # WorkflowOrchestrator Tests
    def test_create_workflow(self, workflow_orchestrator):
        """Test creating workflow."""
        steps = [
            {"type": "navigate", "url": "https://example.com"},
            {"type": "wait", "duration": 1}
        ]
        
        result = workflow_orchestrator.create_workflow("test_flow", steps)
        
        assert result.get("success") is True
        assert result.get("step_count") == 2
    
    def test_execute_workflow(self, workflow_orchestrator, session_manager):
        """Test executing workflow."""
        session_manager.create_session("test", base_url="https://example.com")
        
        steps = [
            {"type": "wait", "duration": 0.1}
        ]
        workflow_orchestrator.create_workflow("test_flow", steps)
        
        result = workflow_orchestrator.execute_workflow("test_flow", "test")
        
        assert result.get("steps_completed") >= 0
    
    # ScreenshotVerification Tests
    def test_compare_screenshots(self, screenshot_verify):
        """Test comparing screenshots."""
        same_img = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        
        result = screenshot_verify.compare_screenshots(same_img, same_img)
        
        assert result.get("success") is True
        assert result.get("identical") is True
    
    # ErrorHandler Tests
    def test_retry_with_backoff(self, error_handler):
        """Test retry with backoff."""
        attempt_count = 0
        
        def failing_func():
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count < 2:
                return {"success": False, "error": "Failed"}
            return {"success": True, "result": "Success"}
        
        result = error_handler.retry_with_backoff(failing_func, max_retries=3)
        
        assert result.get("success") is True
    
    def test_handle_timeout(self, error_handler):
        """Test timeout handling."""
        import time
        
        def quick_func():
            time.sleep(0.1)
            return "Success"
        
        result = error_handler.handle_timeout(quick_func, timeout_seconds=1)
        
        assert result.get("timed_out") is False


# ============================================================================
# ERROR SCENARIO TESTS
# ============================================================================

class TestErrorHandling:
    """Test error handling across all modules."""
    
    def test_invalid_session(self):
        """Test accessing invalid session."""
        from tools.web_automation_tools import SessionManager
        
        sm = SessionManager()
        result = sm.get_cookies("nonexistent")
        
        assert result.get("success") is False
        assert "error" in result
    
    def test_invalid_window_title(self):
        """Test accessing invalid window."""
        from tools.advanced_desktop_tools import WindowManager
        
        wm = WindowManager()
        result = wm.focus_window("NONEXISTENT_WINDOW_XYZ")
        
        assert isinstance(result, dict)
        # Should handle gracefully
        assert "success" in result or "error" in result
    
    def test_invalid_file_path(self):
        """Test saving to invalid path."""
        from tools.document_generation_tools import PowerPointGenerator
        
        ppt = PowerPointGenerator()
        ppt.create_presentation()
        
        result = ppt.save_presentation("/invalid/path/that/does/not/exist/file.pptx")
        
        assert result.get("success") is False
        assert "error" in result


# ============================================================================
# PERFORMANCE TESTS
# ============================================================================

class TestPerformance:
    """Test performance characteristics."""
    
    def test_session_creation_speed(self):
        """Test session creation performance."""
        from tools.web_automation_tools import SessionManager
        import time
        
        sm = SessionManager()
        
        start = time.time()
        for i in range(10):
            sm.create_session(f"session_{i}")
        elapsed = time.time() - start
        
        # Should complete 10 sessions in less than 1 second
        assert elapsed < 1.0
        assert len(sm.sessions) == 10
    
    def test_tool_registry_lookup_speed(self):
        """Test tool registry lookup performance."""
        from tools.registry import ToolRegistry
        from tools.advanced_tools_registry import register_all_advanced_tools
        import time
        
        registry = ToolRegistry()
        register_all_advanced_tools(registry)
        
        start = time.time()
        for _ in range(100):
            registry.list_tools()
        elapsed = time.time() - start
        
        # Should complete 100 lookups in less than 1 second
        assert elapsed < 1.0


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
