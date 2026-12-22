"""
Integration Tests for Advanced Features

Verifies that all 36 tool functions are properly registered and accessible
through the Arani tool registry.

Test Coverage:
- Advanced Desktop Automation (11 functions)
- Document Generation (11 functions)
- Web Automation (14 functions)
"""

import pytest
from tools.registry import ToolRegistry
from tools.advanced_tools_registry import register_all_advanced_tools


class TestAdvancedDesktopIntegration:
    """Test advanced desktop automation tool registration."""
    
    @pytest.fixture
    def registry(self):
        """Create a fresh registry for testing."""
        return ToolRegistry()
    
    def test_register_all_tools(self, registry):
        """Test registering all advanced tools."""
        result = register_all_advanced_tools(registry)
        
        assert result["success"] is True
        assert result["total"] == 38
        assert result["advanced_desktop"] == 13
        assert result["document_generation"] == 11
        assert result["web_automation"] == 14
    
    def test_advanced_desktop_tools_registered(self, registry):
        """Verify all advanced desktop tools are registered."""
        register_all_advanced_tools(registry)
        
        tools = registry.list_tools()
        tool_names = [t["name"] for t in tools]
        
        # Check advanced desktop tools
        expected = [
            "desktop_get_active_window",
            "desktop_focus_window",
            "desktop_minimize_window",
            "desktop_maximize_window",
            "desktop_resize_window",
            "desktop_get_all_windows",
            "desktop_launch_application",
            "desktop_close_application",
            "desktop_get_running_processes",
            "desktop_capture_active_window",
            "desktop_capture_window_by_title",
        ]
        
        for tool_name in expected:
            assert tool_name in tool_names, f"Missing tool: {tool_name}"
    
    def test_document_generation_tools_registered(self, registry):
        """Verify all document generation tools are registered."""
        register_all_advanced_tools(registry)
        
        tools = registry.list_tools()
        tool_names = [t["name"] for t in tools]
        
        # Check document generation tools
        expected = [
            "document_create_presentation",
            "document_add_title_slide",
            "document_add_text_slide",
            "document_add_chart_slide",
            "document_save_presentation",
            "document_create_workbook",
            "document_add_sheet",
            "document_add_data",
            "document_add_formula",
            "document_format_cells",
            "document_save_workbook",
        ]
        
        for tool_name in expected:
            assert tool_name in tool_names, f"Missing tool: {tool_name}"
    
    def test_web_automation_tools_registered(self, registry):
        """Verify all web automation tools are registered."""
        register_all_advanced_tools(registry)
        
        tools = registry.list_tools()
        tool_names = [t["name"] for t in tools]
        
        # Check web automation tools
        expected = [
            "web_create_session",
            "web_save_session",
            "web_load_session",
            "web_get_cookies",
            "web_set_headers",
            "web_get_form_fields",
            "web_fill_form",
            "web_create_workflow",
            "web_execute_workflow",
            "web_capture_before_after",
            "web_compare_screenshots",
            "web_retry_with_backoff",
            "web_handle_timeout",
            "web_handle_network_error",
        ]
        
        for tool_name in expected:
            assert tool_name in tool_names, f"Missing tool: {tool_name}"
    
    def test_tool_descriptions(self, registry):
        """Verify all tools have descriptions."""
        register_all_advanced_tools(registry)
        
        tools = registry.list_tools()
        
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert len(tool["description"]) > 0
            assert tool["name"].startswith(("desktop_", "document_", "web_"))
    
    def test_tool_count(self, registry):
        """Verify correct total tool count."""
        register_all_advanced_tools(registry)
        
        tools = registry.list_tools()
        assert len(tools) == 38


class TestRouterAdvancedFeatureDetection:
    """Test router detection of advanced features."""
    
    @pytest.fixture
    def router(self):
        """Import router without LLM."""
        from core.router import AraniRouter
        return AraniRouter(llm=None)
    
    def test_advanced_desktop_detection(self, router):
        """Test router detects advanced desktop requests."""
        result = router.classify("focus the Chrome window")
        
        assert result["intent"] == "TASK"
        assert "advanced_desktop" in result.get("feature", "")
    
    def test_document_generation_detection(self, router):
        """Test router detects document generation requests."""
        result = router.classify("create a PowerPoint presentation with charts")
        
        assert result["intent"] == "TASK"
        assert "document_generation" in result.get("feature", "")
    
    def test_web_automation_detection(self, router):
        """Test router detects web automation requests."""
        result = router.classify("fill and submit a web form")
        
        assert result["intent"] == "TASK"
        assert "web_automation" in result.get("feature", "")
    
    def test_session_management_detection(self, router):
        """Test router detects session management requests."""
        result = router.classify("create a new web session")
        
        assert result["intent"] == "TASK"
        assert "web_automation" in result.get("feature", "")
    
    def test_workflow_detection(self, router):
        """Test router detects workflow requests."""
        result = router.classify("execute an automation workflow")
        
        assert result["intent"] == "TASK"
        assert "web_automation" in result.get("feature", "")


class TestToolExecutionContract:
    """Test that registered tools can be executed with valid contracts."""
    
    @pytest.fixture
    def registry(self):
        """Create a fresh registry with advanced tools."""
        reg = ToolRegistry()
        register_all_advanced_tools(reg)
        return reg
    
    def test_session_creation_contract(self, registry):
        """Test session creation tool execution contract."""
        # This should not raise a ToolArgumentError
        try:
            result = registry.execute(
                "web_create_session",
                {
                    "session_name": "test_session",
                    "base_url": "https://example.com"
                }
            )
            assert result.get("success") is True
        except Exception as e:
            pytest.fail(f"Session creation failed: {e}")
    
    def test_window_focus_contract(self, registry):
        """Test window focus tool execution contract."""
        # This should not raise a ToolArgumentError
        try:
            result = registry.execute(
                "desktop_focus_window",
                {"window_title": "Test Window"}
            )
            # Result may be failure due to window not existing, but contract should be valid
            assert isinstance(result, dict)
            assert "success" in result
        except Exception as e:
            pytest.fail(f"Window focus contract violated: {e}")
    
    def test_presentation_creation_contract(self, registry):
        """Test presentation creation tool execution contract."""
        try:
            result = registry.execute(
                "document_create_presentation",
                {}
            )
            assert result.get("success") is True
        except Exception as e:
            pytest.fail(f"Presentation creation failed: {e}")


class TestAdvancedFeaturesPattern:
    """Test advanced features detection patterns."""
    
    def test_desktop_patterns(self):
        """Test desktop automation pattern matching."""
        from core.router import _ADVANCED_DESKTOP_PATTERN
        
        test_cases = [
            ("focus the chrome window", True),
            ("minimize all windows", True),
            ("launch notepad", True),
            ("get running processes", True),
            ("take a screenshot", False),  # Uses original pattern
        ]
        
        for text, should_match in test_cases:
            match = _ADVANCED_DESKTOP_PATTERN.search(text)
            if should_match:
                assert match is not None, f"Pattern should match: {text}"
            else:
                assert match is None, f"Pattern should not match: {text}"
    
    def test_document_patterns(self):
        """Test document generation pattern matching."""
        from core.router import _DOCUMENT_GENERATION_PATTERN
        
        test_cases = [
            ("create a presentation", True),
            ("add a chart slide", True),
            ("create a spreadsheet", True),
            ("format cells in excel", True),
            ("write a document", False),  # Too generic
        ]
        
        for text, should_match in test_cases:
            match = _DOCUMENT_GENERATION_PATTERN.search(text)
            if should_match:
                assert match is not None, f"Pattern should match: {text}"
            else:
                assert match is None, f"Pattern should not match: {text}"
    
    def test_web_automation_patterns(self):
        """Test web automation pattern matching."""
        from core.router import _WEB_AUTOMATION_PATTERN
        
        test_cases = [
            ("create a session", True),
            ("fill and submit a form", True),
            ("execute a workflow", True),
            ("navigate to example.com", True),
            ("handle timeout errors", True),
            ("browse the web", False),  # Too generic
        ]
        
        for text, should_match in test_cases:
            match = _WEB_AUTOMATION_PATTERN.search(text)
            if should_match:
                assert match is not None, f"Pattern should match: {text}"
            else:
                assert match is None, f"Pattern should not match: {text}"


class TestAdvancedToolsMetadata:
    """Test metadata for all registered tools."""
    
    @pytest.fixture
    def registry(self):
        """Create a fresh registry with advanced tools."""
        reg = ToolRegistry()
        register_all_advanced_tools(reg)
        return reg
    
    def test_all_tools_have_metadata(self, registry):
        """Verify all tools have proper metadata."""
        tools = registry.list_tools()
        
        assert len(tools) == 38
        
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert tool["name"]
            assert tool["description"]
            assert len(tool["description"]) >= 10
    
    def test_tools_grouped_correctly(self, registry):
        """Verify tools are grouped by module."""
        tools = registry.list_tools()
        tool_names = [t["name"] for t in tools]
        
        desktop_count = len([n for n in tool_names if n.startswith("desktop_")])
        document_count = len([n for n in tool_names if n.startswith("document_")])
        web_count = len([n for n in tool_names if n.startswith("web_")])
        
        assert desktop_count == 13
        assert document_count == 11
        assert web_count == 14


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
